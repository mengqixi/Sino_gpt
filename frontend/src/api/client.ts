const API_BASE = "";

async function request<T>(url: string, options: RequestInit = {}): Promise<T> {
  const response = await fetch(API_BASE + url, {
    ...options,
    headers: options.body instanceof FormData ? options.headers : { "Content-Type": "application/json", ...(options.headers || {}) }
  });
  const text = await response.text();
  let data: any = null;
  if (text) {
    try {
      data = JSON.parse(text);
    } catch {
      data = { detail: text.replace(/<[^>]+>/g, " ").replace(/\s+/g, " ").trim().slice(0, 300) };
    }
  }
  if (!response.ok) {
    throw new Error(data?.detail || "请求失败");
  }
  return data as T;
}

export const api = {
  getPrompts: (taskType?: string) => request<any[]>(`/api/prompts${taskType ? `?task_type=${taskType}` : ""}`),
  createPrompt: (payload: any) => request<any>("/api/prompts", { method: "POST", body: JSON.stringify(payload) }),
  updatePrompt: (id: number, payload: any) => request<any>(`/api/prompts/${id}`, { method: "PATCH", body: JSON.stringify(payload) }),
  deletePrompt: (id: number) => request(`/api/prompts/${id}`, { method: "DELETE" }),
  setPromptDefault: (id: number) => request(`/api/prompts/${id}/set-default`, { method: "POST" }),
  restorePrompt: (id: number) => request(`/api/prompts/${id}/restore`, { method: "POST" }),
  renderPrompt: (payload: any) => request<{ final_prompt: string }>("/api/prompts/render", { method: "POST", body: JSON.stringify(payload) }),
  getApiConfigs: (apiType?: "image_generation" | "text_analysis") =>
    request<any[]>(`/api/api-configs${apiType ? `?api_type=${apiType}` : ""}`),
  getEcommerceTemplates: () => request<any[]>("/api/ecommerce/templates"),
  planEcommerceCampaign: (payload: any) => request<any>("/api/ecommerce/plan", { method: "POST", body: JSON.stringify(payload) }),
  createProductImageTask: (payload: { product_code: string; color: string; previous_task_id?: string | null }) =>
    request<any>("/api/product-images/tasks", { method: "POST", body: JSON.stringify(payload) }),
  getProductImageTask: (taskId: string) => request<any>(`/api/product-images/tasks/${taskId}`),
  getProductImageHistory: () => request<any[]>("/api/product-images/history"),
  deleteProductImageTask: (taskId: string) => request<any>(`/api/product-images/tasks/${taskId}`, { method: "DELETE" }),
  uploadProductImages: (taskId: string, role: string, files: File[]) => {
    const form = new FormData();
    form.append("role", role);
    files.forEach((file) => form.append("files", file));
    return request<any>(`/api/product-images/tasks/${taskId}/images`, { method: "POST", body: form });
  },
  uploadProductVideos: (taskId: string, files: File[]) => {
    const form = new FormData();
    files.forEach((file) => form.append("files", file));
    return request<any>(`/api/product-images/tasks/${taskId}/videos`, { method: "POST", body: form });
  },
  uploadProductVideoFrames: (taskId: string, payload: { files: File[]; video_name: string; duration_seconds: number }) => {
    const form = new FormData();
    payload.files.forEach((file) => form.append("files", file));
    form.append("video_name", payload.video_name);
    form.append("original_video_name", payload.video_name);
    form.append("duration_seconds", String(payload.duration_seconds));
    return request<any>(`/api/product-images/tasks/${taskId}/browser-video-frames`, { method: "POST", body: form });
  },
  deleteProductAsset: (taskId: string, assetId: number) =>
    request<any>(`/api/product-images/tasks/${taskId}/assets/${assetId}`, { method: "DELETE" }),
  analyzeProductImages: (taskId: string, payload: { api_config_id: number; confirmed_call_count: number }) =>
    request<any>(`/api/product-images/tasks/${taskId}/analyze`, { method: "POST", body: JSON.stringify(payload) }),
  selectProductReference: (taskId: string, payload: { role: string; asset_id: number }) =>
    request<any>(`/api/product-images/tasks/${taskId}/references/${payload.role}`, {
      method: "PATCH",
      body: JSON.stringify({ asset_id: payload.asset_id })
    }),
  getProductImageCallPlan: (taskId: string) => request<any>(`/api/product-images/tasks/${taskId}/call-plan`),
  generateProductImages: (taskId: string, payload: { api_config_id: number; confirmed_call_count: number }) =>
    request<any>(`/api/product-images/tasks/${taskId}/generate`, { method: "POST", body: JSON.stringify(payload) }),
  resumeProductImages: (taskId: string, payload: { api_config_id: number; confirmed_call_count: number; acknowledge_possible_charge?: boolean }) =>
    request<any>(`/api/product-images/tasks/${taskId}/resume`, { method: "POST", body: JSON.stringify(payload) }),
  regenerateProductImage: (taskId: string, outputRole: string, payload: { api_config_id: number; confirmed_call_count: number; acknowledge_possible_charge?: boolean }) =>
    request<any>(`/api/product-images/tasks/${taskId}/outputs/${outputRole}/regenerate`, {
      method: "POST",
      body: JSON.stringify(payload)
    }),
  saveProductTransparent: (taskId: string, payload: { image_data_url: string }) =>
    request<any>(`/api/product-images/tasks/${taskId}/outputs/front_transparent`, {
      method: "PUT",
      body: JSON.stringify(payload)
    }),
  uploadProductTransparent: (taskId: string, file: File) => {
    const form = new FormData();
    form.append("file", file);
    return request<any>(`/api/product-images/tasks/${taskId}/outputs/front_transparent/file`, {
      method: "POST",
      body: form
    });
  },
  cropProductLogo: (taskId: string, payload: { left: number; top: number; right: number; bottom: number }) =>
    request<any>(`/api/product-images/tasks/${taskId}/outputs/logo_detail/crop`, {
      method: "PATCH",
      body: JSON.stringify(payload)
    }),
  prewarmHeavyTask: (feature: "cutout" | "organizer" | "recolor") =>
    request<{ feature: string; status: string }>(`/api/heavy-tasks/prewarm/${feature}`, { method: "POST" }),
  deleteProductSources: (taskId: string) =>
    request<any>(`/api/product-images/tasks/${taskId}/sources/cleanup`, { method: "POST" }),
  analyzeVipOrganizer: (payload: any, signal?: AbortSignal) => request<any>("/api/vip-organizer/analyze", { method: "POST", body: JSON.stringify(payload), signal }),
  analyzeVipOrganizerWithApi: (payload: any, signal?: AbortSignal) => request<any>("/api/vip-organizer/analyze-with-api", { method: "POST", body: JSON.stringify(payload), signal }),
  getVipAnalysisConfig: () => request<any>("/api/vip-organizer/analysis-config"),
  previewVipOrganizer: (payload: any, signal?: AbortSignal) => request<any>("/api/vip-organizer/preview", {
    method: "POST",
    body: JSON.stringify(payload),
    signal
  }),
  previewVipOrganizerSlot: (payload: any, signal?: AbortSignal) => request<any>("/api/vip-organizer/preview-slot", {
    method: "POST",
    body: JSON.stringify(payload),
    signal
  }),
  cancelVipOrganizerSlotPreview: (payload: any) => request<any>("/api/vip-organizer/preview-slot/cancel", {
    method: "POST",
    body: JSON.stringify(payload)
  }),
  getVipOrganizerLayerInfo: (imageId: number, crop: Record<string, number>, signal?: AbortSignal) => {
    const params = new URLSearchParams(Object.fromEntries(
      Object.entries(crop).map(([key, value]) => [key, value.toFixed(6)])
    ));
    return request<any>(`/api/vip-organizer/assets/${imageId}/organizer-layer-info?${params.toString()}`, { signal });
  },
  exportVipOrganizer: (payload: any) => request<{
    download_url: string | null;
    previews: string[];
    generated_count: number;
    missing: string[];
  }>("/api/vip-organizer/export", { method: "POST", body: JSON.stringify(payload) }),
  startVipOrganizerSession: (previousSessionId?: string) => request<{ session_id: string }>("/api/vip-organizer/session", {
    method: "POST",
    body: JSON.stringify({ previous_session_id: previousSessionId || null })
  }),
  resumeVipOrganizerSession: (sessionId: string) => request<{ session_id: string; assets: Record<string, any[]> }>("/api/vip-organizer/session/resume", {
    method: "POST",
    body: JSON.stringify({ session_id: sessionId })
  }),
  cleanupVipOrganizerSession: (sessionId: string) =>
    request<{ deleted: boolean }>("/api/vip-organizer/session/cleanup", {
      method: "POST",
      body: JSON.stringify({ session_id: sessionId })
    }),
  uploadVipOrganizerAssets: (sessionId: string, assetType: string, files: File[]) => {
    const form = new FormData();
    form.append("session_id", sessionId);
    form.append("asset_type", assetType);
    files.forEach((file) => form.append("files", file));
    return request<any[]>("/api/vip-organizer/upload", { method: "POST", body: form });
  },
  deleteVipOrganizerAsset: (sessionId: string, imageId: number) =>
    request<{ deleted: boolean }>(`/api/vip-organizer/assets/${imageId}?session_id=${encodeURIComponent(sessionId)}`, {
      method: "DELETE"
    }),
  prepareVipOrganizerCutout: (sessionId: string, file: File) => {
    const form = new FormData();
    form.append("session_id", sessionId);
    form.append("file", file);
    return request<any>("/api/vip-organizer/prepare-cutout", { method: "POST", body: form });
  },
  createApiConfig: (payload: any) => request<any>("/api/api-configs", { method: "POST", body: JSON.stringify(payload) }),
  updateApiConfig: (id: number, payload: any) => request<any>(`/api/api-configs/${id}`, { method: "PATCH", body: JSON.stringify(payload) }),
  deleteApiConfig: (id: number) => request(`/api/api-configs/${id}`, { method: "DELETE" }),
  setApiConfigDefault: (id: number) => request(`/api/api-configs/${id}/set-default`, { method: "POST" }),
  testApiConfig: (id: number) => request<any>(`/api/api-configs/${id}/test`, { method: "POST" }),
  uploadImage: (file: File) => {
    const form = new FormData();
    form.append("file", file);
    return request<any>("/api/upload", { method: "POST", body: form });
  },
  uploadImages: (files: File[]) => Promise.all(files.map((file) => api.uploadImage(file))),
  analyzeRecolor: (payload: any) => request<any>("/api/recolor/analyze", { method: "POST", body: JSON.stringify(payload) }),
  selectRecolorHardware: (payload: any) => request<any>("/api/recolor/select", { method: "POST", body: JSON.stringify(payload) }),
  previewRecolor: (payload: any) => request<any>("/api/recolor/preview", { method: "POST", body: JSON.stringify(payload) }),
  applyRecolor: (payload: any) => request<any>("/api/recolor/apply", { method: "POST", body: JSON.stringify(payload) }),
  reuseRecolor: (payload: any) => request<any>("/api/recolor/reuse", { method: "POST", body: JSON.stringify(payload) }),
  generate: (payload: any) => request<any>("/api/generate", { method: "POST", body: JSON.stringify(payload) }),
  getJob: (id: number) => request<any>(`/api/jobs/${id}`),
  reuseGeneratedImage: (id: number) => request<any>(`/api/generated-images/${id}/reuse`, { method: "POST" }),
  splitGeneratedImage: (id: number) => request<any>(`/api/generated-images/${id}/split-grid`, { method: "POST" }),
  cropGeneratedImage: (id: number, payload: { left: number; top: number; right: number; bottom: number }) =>
    request<any>(`/api/generated-images/${id}/crop`, { method: "POST", body: JSON.stringify(payload) }),
  getHistory: () => request<any[]>("/api/history"),
  deleteJob: (id: number) => request(`/api/jobs/${id}`, { method: "DELETE" })
};
