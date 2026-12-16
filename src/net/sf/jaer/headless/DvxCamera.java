package net.sf.jaer.headless;

import ch.unizh.ini.jaer.chip.retina.DVXplorer;
import ch.unizh.ini.jaer.chip.retina.DVXplorerMicro;
import java.io.IOException;
import java.nio.ByteBuffer;
import java.nio.ByteOrder;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.List;
import net.sf.jaer.chip.AEChip;
import net.sf.jaer.event.EventPacket;
import net.sf.jaer.event.PacketBundle;
import net.sf.jaer.event.PacketType;
import net.sf.jaer.event.PolarityEvent;
import net.sf.jaer.eventio.aedat4.Aedat4FileInputStream;
import net.sf.jaer.eventio.aedat4.Aedat4FileOutputStream;
import net.sf.jaer.hardwareinterface.HardwareInterfaceException;
import net.sf.jaer.hardwareinterface.usb.cypressfx3libusb.DVXplorerFX3HardwareInterface;
import net.sf.jaer.hardwareinterface.usb.cypressfx3libusb.LibUsb3HardwareInterfaceFactory;

/** Single-reader DVXplorer session. No AEViewer, rendering or UDP control. */
public final class DvxCamera implements AutoCloseable {
    private final DVXplorerFX3HardwareInterface driver;
    private final DVXplorer chip;
    private boolean closed;
    private Aedat4FileOutputStream recording;

    private static List<DVXplorerFX3HardwareInterface> scan() throws HardwareInterfaceException {
        var factory = LibUsb3HardwareInterfaceFactory.instance();
        var cameras = new ArrayList<DVXplorerFX3HardwareInterface>();
        int count = factory.getNumInterfacesAvailable();
        for (int i = 0; i < count; i++) {
            if (factory.getInterface(i) instanceof DVXplorerFX3HardwareInterface dvx) {
                cameras.add(dvx);
            }
        }
        return cameras;
    }

    public static String[] devices() throws HardwareInterfaceException {
        return scan().stream().map(d -> d.isMipiCX3Device() ? "DVXplorer Micro" : "DVXplorer")
                .toArray(String[]::new);
    }

    private static DVXplorer createChip(boolean micro) {
        AEChip.beginHeadlessMinimal();
        try {
            return micro ? new DVXplorerMicro() : new DVXplorer();
        } finally {
            AEChip.endHeadlessMinimal();
        }
    }

    public DvxCamera(int index) throws HardwareInterfaceException, InterruptedException {
        if (!java.awt.GraphicsEnvironment.isHeadless()) {
            throw new IllegalStateException("Start Java with -Djava.awt.headless=true");
        }
        var cameras = scan();
        if (index < 0 || index >= cameras.size()) {
            throw new IllegalArgumentException("No DVXplorer at index " + index);
        }
        driver = cameras.get(index);
        chip = createChip(driver.isMipiCX3Device());
        try {
            chip.setHardwareInterface(driver);
            driver.open();
            chip.dvxConfig();
            var biases = chip.getBiasgen();
            biases.sendConfiguration(biases);
            driver.setEventAcquisitionEnabled(true);
            if (driver.isMipiCX3Device()) {
                // Micro can deliver buffered events from the previous USB session
                // before its timestamp counter restarts. Discard startup packets.
                for (int i = 0; i < 20; i++) {
                    Thread.sleep(10);
                    acquire();
                }
            }
        } catch (Exception e) {
            driver.close();
            chip.cleanup();
            throw e;
        }
    }

    /** Record subsequent acquisitions until close. Never replace a recording. */
    public synchronized void startRecording(String filename) throws IOException {
        if (closed || recording != null) {
            throw new IllegalStateException("Requires an open camera without an active recording");
        }
        var file = Files.createFile(Path.of(filename)).toFile();
        recording = new Aedat4FileOutputStream(file, chip);
    }

    /** Copy before the next acquisition reuses the driver's packet pool. */
    public synchronized byte[] read() throws HardwareInterfaceException, IOException {
        var bundle = nextBundle();
        return bundle == null ? new byte[0] : pack(bundle);
    }

    /** Count or record on the Java side without copying events through JNI. */
    public synchronized int pollCount() throws HardwareInterfaceException, IOException {
        var bundle = nextBundle();
        return bundle == null ? 0 : bundle.getNumPolarityEvents();
    }

    private PacketBundle nextBundle() throws HardwareInterfaceException, IOException {
        if (closed) {
            throw new IllegalStateException("Camera is closed");
        }
        PacketBundle bundle = acquire();
        if (driver.overrunOccurred()) {
            throw new IOException("USB event buffer overrun, capture is incomplete");
        }
        if (bundle == null || bundle.isEmpty()) {
            return null;
        }
        if (recording != null) {
            recording.writeBundle(bundle);
        }
        return bundle;
    }

    private PacketBundle acquire() throws HardwareInterfaceException {
        PacketBundle bundle = driver.acquireAvailablePacketBundle();
        if (bundle == null) {
            var raw = driver.acquireAvailableEventsFromDriver();
            if (raw == null || raw.getNumEvents() == 0) {
                return null;
            }
            bundle = chip.getEventExtractor().extractBundle(raw);
        }
        return bundle;
    }

    /** Replay the polarity stream of a single-camera DVXplorer recording. */
    public static final class Replay implements AutoCloseable {
        private final DVXplorer chip;
        private final Aedat4FileInputStream input;

        public Replay(String filename) throws IOException {
            chip = createChip(true);
            try {
                input = new Aedat4FileInputStream(Path.of(filename).toFile(), chip);
                input.setRepeat(false);
            } catch (IOException | RuntimeException e) {
                chip.cleanup();
                throw e;
            }
        }

        public byte[] read(int count) throws IOException {
            if (count <= 0) {
                throw new IllegalArgumentException("Batch size must be positive");
            }
            while (input.position() < input.size()) {
                var raw = input.readPacketByNumber(count);
                var bundle = chip.getEventExtractor().extractBundle(raw);
                if (bundle.getNumPolarityEvents() > 0) {
                    return pack(bundle);
                }
            }
            return new byte[0];
        }

        @Override
        public void close() throws IOException {
            try {
                input.close();
            } finally {
                chip.cleanup();
            }
        }
    }

    static byte[] pack(PacketBundle bundle) {
        var bytes = ByteBuffer.allocate(Math.multiplyExact(bundle.getNumPolarityEvents(), 9))
                .order(ByteOrder.LITTLE_ENDIAN);
        for (var packet : bundle) {
            if (packet.getPacketType() != PacketType.POLARITY) {
                continue;
            }
            var events = (EventPacket<?>) packet;
            for (int i = 0; i < events.getSize(); i++) {
                var e = (PolarityEvent) events.getEvent(i);
                bytes.putInt(e.timestamp).putShort(e.x).putShort(e.y).put((byte) e.getPolarityType());
            }
        }
        return bytes.array();
    }

    @Override
    public synchronized void close() throws IOException {
        if (!closed) {
            closed = true;
            try {
                driver.close();
            } finally {
                try {
                    if (recording != null) {
                        recording.close();
                    }
                } finally {
                    chip.cleanup();
                }
            }
        }
    }
}
