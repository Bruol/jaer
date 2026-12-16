package net.sf.jaer.headless;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertNotNull;
import static org.junit.Assert.assertNull;
import static org.junit.Assert.assertTrue;

import ch.unizh.ini.jaer.chip.retina.DVS128;
import ch.unizh.ini.jaer.chip.retina.DVXplorer;
import ch.unizh.ini.jaer.chip.retina.DVXplorerMicro;
import eu.seebetter.ini.chips.davis.Davis346blue;
import java.awt.GraphicsEnvironment;
import java.io.File;
import java.nio.ByteBuffer;
import java.nio.ByteOrder;
import java.nio.file.Files;
import net.sf.jaer.chip.AEChip;
import net.sf.jaer.event.EventPacket;
import net.sf.jaer.event.PacketBundle;
import net.sf.jaer.event.PolarityEvent;
import net.sf.jaer.eventio.aedat4.Aedat4FileOutputStream;
import net.sf.jaer.graphics.ChipCanvas;
import org.junit.Test;

/**
 * Verifies minimal headless AEChip opt-in and GL-free ChipCanvas construction under
 * {@code -Djava.awt.headless=true}.
 */
public class HeadlessChipConstructionTest {

    @Test
    public void minimalHeadlessOptInIsScopedAndReentrant() {
        assertFalse(AEChip.isHeadlessMinimal());
        AEChip.beginHeadlessMinimal();
        try {
            assertTrue(AEChip.isHeadlessMinimal());
            AEChip.beginHeadlessMinimal();
            try {
                DVXplorer classic = new DVXplorer();
                assertNull(classic.getCanvas());
                assertNotNull(classic.getFilterChain());
                assertTrue(classic.getFilterChain().isEmpty());

                DVXplorerMicro micro = new DVXplorerMicro();
                assertNull(micro.getCanvas());
                assertNotNull(micro.getFilterChain());
                assertTrue(micro.getFilterChain().isEmpty());
            } finally {
                AEChip.endHeadlessMinimal();
            }
            assertTrue(AEChip.isHeadlessMinimal());
        } finally {
            AEChip.endHeadlessMinimal();
        }
        assertFalse(AEChip.isHeadlessMinimal());
    }

    @Test
    public void otherChipsKeepNonNullCanvasWithoutGlWhenHeadless() {
        boolean needPreviewGuard = !GraphicsEnvironment.isHeadless();
        if (needPreviewGuard) {
            ChipCanvas.beginPreviewHeadless();
        }
        try {
            DVS128 dvs = new DVS128();
            assertNotNull(dvs.getCanvas());
            assertNull(dvs.getCanvas().getCanvas());

            Davis346blue davis = new Davis346blue();
            assertNotNull(davis.getCanvas());
            assertNull(davis.getCanvas().getCanvas());

            DVXplorer dvx = new DVXplorer();
            assertNotNull(dvx.getCanvas());
            assertNull(dvx.getCanvas().getCanvas());
        } finally {
            if (needPreviewGuard) {
                ChipCanvas.endPreviewHeadless();
            }
        }
    }

    @Test
    public void replayRoundTripUsesMinimalHeadlessChip() throws Exception {
        File tmp = Files.createTempFile("dvx-headless-", ".aedat4").toFile();
        try {
            DVXplorerMicro chip;
            AEChip.beginHeadlessMinimal();
            try {
                chip = new DVXplorerMicro();
            } finally {
                AEChip.endHeadlessMinimal();
            }
            EventPacket<PolarityEvent> packet = new EventPacket<>(PolarityEvent.class);
            var out = packet.outputIterator();
            PolarityEvent e0 = (PolarityEvent) out.nextOutput();
            e0.timestamp = 500;
            e0.x = 10;
            e0.y = 21;
            e0.setPolarity(PolarityEvent.Polarity.Off);
            PolarityEvent e1 = (PolarityEvent) out.nextOutput();
            e1.timestamp = 1500;
            e1.x = 639;
            e1.y = 479;
            e1.setPolarity(PolarityEvent.Polarity.On);

            PacketBundle bundle = new PacketBundle();
            bundle.add(packet);
            try (Aedat4FileOutputStream stream = new Aedat4FileOutputStream(tmp, chip)) {
                stream.writeBundle(bundle);
            }

            try (DvxCamera.Replay replay = new DvxCamera.Replay(tmp.getAbsolutePath())) {
                byte[] bytes = replay.read(16);
                assertEquals(18, bytes.length);
                ByteBuffer buf = ByteBuffer.wrap(bytes).order(ByteOrder.LITTLE_ENDIAN);
                assertEquals(0, buf.getInt());
                assertEquals(10, buf.getShort());
                assertEquals(21, buf.getShort());
                assertEquals(0, buf.get());
                assertEquals(1000, buf.getInt());
                assertEquals(639, buf.getShort());
                assertEquals(479, buf.getShort());
                assertEquals(1, buf.get());
                assertEquals(0, replay.read(16).length);
            }
            assertFalse(AEChip.isHeadlessMinimal());
        } finally {
            tmp.delete();
        }
    }
}
