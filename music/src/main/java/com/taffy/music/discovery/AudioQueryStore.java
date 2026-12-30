package com.taffy.music.discovery;

import com.fasterxml.jackson.databind.JsonNode;
import jakarta.annotation.PreDestroy;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.stereotype.Component;
import org.springframework.web.multipart.MultipartFile;

import java.io.IOException;
import java.time.Clock;
import java.time.Duration;
import java.util.*;
import java.util.concurrent.*;

/** Single-instance, transient audio queries. Raw audio is held only by bounded encoding work. */
@Component
public class AudioQueryStore {
    static final int MAX_BYTES = 10 * 1024 * 1024;
    private static final long TTL = Duration.ofHours(24).toMillis();
    private final Map<String, Job> jobs = new HashMap<>();
    private final DiscoveryClient worker;
    private final DiscoveryProperties config;
    private final Clock clock;
    private final ThreadPoolExecutor queue = new ThreadPoolExecutor(1, 1, 0, TimeUnit.SECONDS,
            new ArrayBlockingQueue<>(3), r -> new Thread(r, "discovery-audio"));
    private final ScheduledExecutorService cleanup = Executors.newSingleThreadScheduledExecutor(r -> {
        Thread thread = new Thread(r, "discovery-expiry");
        thread.setDaemon(true);
        return thread;
    });

    private static final class Job {
        final long owner, expires;
        String state = "queued";
        String error;
        JsonNode vector;
        Job(long owner, long expires) { this.owner = owner; this.expires = expires; }
    }

    @Autowired
    public AudioQueryStore(DiscoveryClient worker, DiscoveryProperties config) {
        this(worker, config, Clock.systemUTC());
    }

    AudioQueryStore(DiscoveryClient worker, DiscoveryProperties config, Clock clock) {
        this.worker = worker;
        this.config = config;
        this.clock = clock;
        cleanup.scheduleWithFixedDelay(this::expire, 1, 1, TimeUnit.MINUTES);
    }

    private synchronized void expire() {
        long now = clock.millis();
        jobs.values().removeIf(job -> job.expires <= now);
    }

    private static DiscoveryException full() {
        return new DiscoveryException(429, "audio_limit", "临时音频任务已达上限，请稍后重试");
    }

    public synchronized Map<String, String> submit(long owner, MultipartFile file) throws IOException {
        if (file.isEmpty()) throw DiscoveryException.invalid();
        if (file.getSize() > MAX_BYTES)
            throw new DiscoveryException(413, "request_too_large", "音频不能超过 10 MiB");
        String name = Objects.toString(file.getOriginalFilename(), "").toLowerCase(Locale.ROOT);
        if (!name.endsWith(".mp3") && !name.endsWith(".wav"))
            throw new DiscoveryException(415, "unsupported_audio", "请选择 MP3 或 WAV 音频");
        expire();
        if (jobs.size() >= 1024 || queue.getQueue().remainingCapacity() == 0) throw full();
        int owned = 0;
        for (Job job : jobs.values()) {
            if (job.owner == owner && (++owned >= 32 || job.state.equals("processing") || job.state.equals("queued")))
                throw full();
        }
        byte[] bytes;
        try (var input = file.getInputStream()) {
            bytes = input.readNBytes(MAX_BYTES + 1);
        }
        if (bytes.length != file.getSize() || bytes.length > MAX_BYTES) throw DiscoveryException.invalid();
        String id = UUID.randomUUID().toString();
        Job job = new Job(owner, clock.millis() + TTL);
        jobs.put(id, job);
        try {
            queue.execute(() -> encode(job, bytes));
        } catch (RejectedExecutionException e) {
            jobs.remove(id);
            Arrays.fill(bytes, (byte) 0);
            throw full();
        }
        return Map.of("query_audio_id", id, "status", "queued");
    }

    private void encode(Job job, byte[] bytes) {
        synchronized (this) { job.state = "processing"; }
        try {
            JsonNode data = worker.encodeAudio(bytes);
            if (!config.getModelVersion().equals(data.path("model_version").asText())
                    || !config.getIndexVersion().equals(data.path("index_version").asText()))
                throw DiscoveryException.unavailable();
            JsonNode vector = data.path("vector");
            if (!vector.isArray() || vector.size() != 512) throw DiscoveryException.unavailable();
            double norm = 0;
            for (JsonNode element : vector) {
                if (!element.isNumber()) throw DiscoveryException.unavailable();
                norm += element.doubleValue() * element.doubleValue();
            }
            if (!Double.isFinite(norm) || Math.abs(Math.sqrt(norm) - 1) > 1e-4)
                throw DiscoveryException.unavailable();
            synchronized (this) { job.vector = vector; job.state = "ready"; }
        } catch (RuntimeException e) {
            synchronized (this) {
                job.error = e instanceof DiscoveryException de ? de.kind : "search_unavailable";
                job.state = "failed";
            }
        } finally {
            Arrays.fill(bytes, (byte) 0);
        }
    }

    private Job lookup(long owner, String id) {
        Job job = jobs.get(id);
        if (job == null || job.owner != owner || clock.millis() >= job.expires)
            throw new DiscoveryException(404, "audio_unavailable", "临时音频不存在或已过期，请重新上传");
        return job;
    }

    public synchronized Map<String, String> status(long owner, String id) {
        Job job = lookup(owner, id);
        if (job.error != null) return Map.of("query_audio_id", id, "status", job.state, "error_type", job.error);
        return Map.of("query_audio_id", id, "status", job.state);
    }

    public synchronized JsonNode vector(long owner, String id) {
        Job job = lookup(owner, id);
        if (job.vector == null)
            throw new DiscoveryException(409, "audio_not_ready", "音频尚未就绪或处理失败");
        return job.vector;
    }

    @PreDestroy
    public synchronized void close() {
        cleanup.shutdownNow();
        queue.shutdownNow();
        jobs.clear();
    }
}
