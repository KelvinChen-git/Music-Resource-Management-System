package com.taffy.music.discovery;

public class DiscoveryException extends RuntimeException {
    public final int status;
    public final String kind;
    final boolean busy;
    public DiscoveryException(int status, String kind, String message) {
        this(status, kind, message, false);
    }
    private DiscoveryException(int status, String kind, String message, boolean busy) {
        super(message);
        this.busy = busy;
        this.status = status;
        this.kind = kind;
    }
    public static DiscoveryException invalid() {
        return new DiscoveryException(400, "invalid_input", "检索参数无效");
    }
    public static DiscoveryException unavailable() {
        return unavailable(false);
    }
    static DiscoveryException unavailable(boolean busy) {
        return new DiscoveryException(503, "search_unavailable", "检索服务暂不可用", busy);
    }
}
