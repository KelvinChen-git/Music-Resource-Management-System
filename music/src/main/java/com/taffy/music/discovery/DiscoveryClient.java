package com.taffy.music.discovery;

import com.fasterxml.jackson.core.JsonParser;
import com.fasterxml.jackson.databind.JsonNode;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.slf4j.MDC;
import com.fasterxml.jackson.databind.ObjectMapper;
import org.springframework.stereotype.Component;
import java.net.URI;
import java.net.http.*;
import java.time.Duration;
import java.io.InputStream;
import java.util.Set;

@Component
public class DiscoveryClient {
    private static final Logger TRACE = LoggerFactory.getLogger("sonora.discovery");
    private final DiscoveryProperties properties;
    private final ObjectMapper json;
    private final HttpClient client = HttpClient.newBuilder().connectTimeout(Duration.ofSeconds(2))
            .followRedirects(HttpClient.Redirect.NEVER).build();
    public DiscoveryClient(DiscoveryProperties properties, ObjectMapper mapper) {
        this.properties = properties;
        this.json = mapper.copy().enable(JsonParser.Feature.STRICT_DUPLICATE_DETECTION)
                .enable(com.fasterxml.jackson.databind.DeserializationFeature.FAIL_ON_TRAILING_TOKENS);
    }
    public JsonNode search(JsonNode body) {
        return send(body, null);
    }
    public JsonNode encodeAudio(byte[] bytes) {
        return send(null, bytes);
    }
    private JsonNode send(JsonNode body, byte[] audio) {
        try {
            URI base = URI.create(properties.getUrl());
            if (!"http".equals(base.getScheme()) || !Set.of("127.0.0.1", "localhost", "[::1]", "::1").contains(base.getHost())
                    || base.getPort() < 1 || base.getUserInfo() != null || base.getQuery() != null || base.getFragment() != null
                    || !(base.getPath().isEmpty() || base.getPath().equals("/")) || properties.getSecret().length() < 32)
                throw DiscoveryException.unavailable();
            long started = System.nanoTime();
            boolean upload = audio != null;
            byte[] encoded = upload ? audio : json.writeValueAsBytes(body);
            if (encoded.length > (upload ? AudioQueryStore.MAX_BYTES : 2 * 1024 * 1024)) throw DiscoveryException.unavailable();
            var builder = HttpRequest.newBuilder(base.resolve(upload ? "/internal/encode-audio" : "/internal/search"))
                    .timeout(Duration.ofSeconds(upload ? 45 : 8))
                    .header("Content-Type", upload ? "application/octet-stream" : "application/json")
                    .header("Authorization", "Bearer " + properties.getSecret())
                    .POST(HttpRequest.BodyPublishers.ofByteArray(encoded));
            String id = MDC.get("discoveryTrace");
            if (TRACE.isDebugEnabled() && id != null) builder.header("X-Discovery-Trace", id);
            long sent = System.nanoTime();
            var response = client.send(builder.build(), HttpResponse.BodyHandlers.ofInputStream());
            try (InputStream input = response.body()) {
                byte[] raw = input.readNBytes(65537);
                if (raw.length > 65536) throw DiscoveryException.unavailable();
                JsonNode data = json.readTree(raw);
                TRACE.debug("discovery_rpc id={} status={} serialize_ns={} roundtrip_ns={}",
                        id, response.statusCode(), sent - started, System.nanoTime() - sent);
                if (upload && response.statusCode() != 200) {
                    String kind = data == null ? "" : data.path("error_type").asText();
                    if (Set.of("unsupported_audio", "invalid_audio", "invalid_duration", "busy").contains(kind))
                        throw new DiscoveryException(response.statusCode(), kind, "音频处理失败");
                    throw DiscoveryException.unavailable();
                }
                if (!upload && response.statusCode() == 503 && data != null && "busy".equals(data.path("error_type").asText()))
                    throw DiscoveryException.unavailable(true); // Preserve public error; classify internally.
                if (!upload && response.statusCode() == 409 && data != null && body.has("reference_track")
                        && "reference_unavailable".equals(data.path("error_type").asText()))
                    throw new DiscoveryException(409, "reference_unavailable", "参考歌曲尚未索引或内容已变化，请稍后再试");
                if (response.statusCode() == 400 && data != null && "query_tokens_exceeded".equals(data.path("error_type").asText()))
                    throw new DiscoveryException(400, "query_tokens_exceeded", "完整描述超过256个模型token，请缩短描述");
                if (response.statusCode() == 503 && data != null && "fixture_query_unavailable".equals(data.path("error_type").asText()))
                    throw new DiscoveryException(503, "fixture_query_unavailable", "当前为合成联调，请使用已配置的固定示例");
                if (response.statusCode() != 200 || data == null) throw DiscoveryException.unavailable();
                return data;
            }
        } catch (DiscoveryException e) { throw e; }
        catch (InterruptedException e) { Thread.currentThread().interrupt(); throw DiscoveryException.unavailable(); }
        catch (Exception e) { throw DiscoveryException.unavailable(); }
    }
}
