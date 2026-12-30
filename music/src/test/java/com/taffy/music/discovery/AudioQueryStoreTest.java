package com.taffy.music.discovery;

import com.fasterxml.jackson.databind.ObjectMapper;
import com.fasterxml.jackson.databind.node.ObjectNode;
import org.junit.jupiter.api.*;
import org.springframework.mock.web.MockMultipartFile;
import java.time.Clock;
import java.time.Duration;
import java.util.Map;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;
import static org.junit.jupiter.api.Assertions.*;
import static org.mockito.Mockito.*;

class AudioQueryStoreTest {
    final DiscoveryClient worker = mock(DiscoveryClient.class);
    final Clock clock = mock(Clock.class);
    final DiscoveryProperties config = new DiscoveryProperties();
    final AudioQueryStore store = new AudioQueryStore(worker, config, clock);
    final MockMultipartFile file = new MockMultipartFile("file", "local.wav", "audio/wav", new byte[]{1,2,3});
    final ObjectNode encoded = new ObjectMapper().createObjectNode();

    @BeforeEach void setup() {
        config.setModelVersion("model");
        config.setIndexVersion("index");
        encoded.put("model_version","model").put("index_version","index");
        var vector = encoded.putArray("vector");
        for (int i=0; i<512; i++) vector.add(i == 0 ? 1.0 : 0.0);
        when(worker.encodeAudio(any())).thenReturn(encoded);
    }

    @AfterEach void close() { store.close(); }

    private Map<String,String> poll(String id) throws Exception {
        for (int i=0; i<200; i++) {
            Map<String,String> task = store.status(1,id);
            if (task.get("status").matches("ready|failed")) return task;
            Thread.sleep(10);
        }
        throw new AssertionError("Encoding did not finish");
    }

    @Test void privateReadyExpiresExactlyAt24Hours() throws Exception {
        var receipt = store.submit(1,file);
        String id = receipt.get("query_audio_id");
        assertEquals("queued",receipt.get("status"));
        assertEquals(Map.of("status","ready","query_audio_id",id),poll(id));
        assertEquals(404,assertThrows(DiscoveryException.class,()->store.status(2,id)).status);
        assertEquals(404,assertThrows(DiscoveryException.class,()->store.vector(2,id)).status);
        long day = Duration.ofHours(24).toMillis();
        when(clock.millis()).thenReturn(day-1);
        assertEquals(512,store.vector(1,id).size());
        when(clock.millis()).thenReturn(day);
        assertEquals(404,assertThrows(DiscoveryException.class,()->store.vector(1,id)).status);
        assertEquals(404,assertThrows(DiscoveryException.class,()->store.status(1,id)).status);
    }

    @Test void pendingWorkAndCapacityAreBounded() throws Exception {
        CountDownLatch started = new CountDownLatch(1), finish = new CountDownLatch(1);
        when(worker.encodeAudio(any())).thenAnswer(call -> {
            started.countDown();
            finish.await(3, TimeUnit.SECONDS);
            return encoded;
        });
        String id = store.submit(1,file).get("query_audio_id");
        try {
            assertTrue(started.await(2,TimeUnit.SECONDS));
            assertEquals("processing",store.status(1,id).get("status"));
            assertEquals(409,assertThrows(DiscoveryException.class,()->store.vector(1,id)).status);
            assertEquals(429,assertThrows(DiscoveryException.class,()->store.submit(1,file)).status);
            for (int i=2; i<=4; i++) store.submit(i,file);
            assertEquals(429,assertThrows(DiscoveryException.class,()->store.submit(5,file)).status);
        } finally {
            finish.countDown();
        }
        assertEquals("ready",poll(id).get("status"));
    }

    @Test void versionMismatchAndInvalidVectorsNeverBecomeReady() throws Exception {
        encoded.put("index_version","stale");
        assertEquals("failed",poll(store.submit(1,file).get("query_audio_id")).get("status"));
        encoded.put("index_version","index");
        encoded.withArray("vector").removeAll();
        assertEquals("failed",poll(store.submit(1,file).get("query_audio_id")).get("status"));
        for (int i=0; i<512; i++) encoded.withArray("vector").add(0.);
        assertEquals("failed",poll(store.submit(1,file).get("query_audio_id")).get("status"));
    }

    @Test void workerFailuresAreSanitized() throws Exception {
        when(worker.encodeAudio(any())).thenThrow(new IllegalArgumentException("private name"));
        String id = store.submit(1,file).get("query_audio_id");
        assertEquals(Map.of("query_audio_id",id,"status","failed","error_type","search_unavailable"),poll(id));
        assertEquals(409,assertThrows(DiscoveryException.class,()->store.vector(1,id)).status);
    }

    @Test void badInputNeverReachesWorker() {
        for (var invalid : new MockMultipartFile[]{
                new MockMultipartFile("file", "empty.wav", null, new byte[0]),
                new MockMultipartFile("file", "fake.exe", null, new byte[]{1}),
                new MockMultipartFile("file", "big.mp3", null, new byte[AudioQueryStore.MAX_BYTES+1])}) {
            assertThrows(DiscoveryException.class,()->store.submit(1,invalid));
        }
        verifyNoInteractions(worker);
    }
}
