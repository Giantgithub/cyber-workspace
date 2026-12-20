export class ApiError extends Error {
  status: number;
  constructor(message: string, status: number) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

export const api = {
  cyberWorkspace: async (mode: "live" | "demo" = "live", etag?: string, signal?: AbortSignal): Promise<{ notModified: boolean; etag?: string; data?: import("./types").CyberWorkspaceSnapshot }> => {
    const headers = new Headers();
    if (etag) headers.set("If-None-Match", etag);
    const response = await fetch(`/api/cyber-workspace?mode=${mode}`, { headers, credentials: "include", signal });
    if (response.status === 304) return { notModified: true, etag: response.headers.get("ETag") || etag };
    if (!response.ok) {
      const body = await response.json().catch(() => ({ detail: response.statusText }));
      throw new ApiError(body.detail || response.statusText, response.status);
    }
    const data = await response.json() as import("./types").CyberWorkspaceSnapshot;
    // Older servers did not include a separate Claude Code queue.
    data.queues.claude ??= [];
    return { notModified: false, etag: response.headers.get("ETag") || undefined, data };
  },
};
