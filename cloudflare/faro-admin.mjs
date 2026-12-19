// Worker dedicado. Activar Access en All traffic SOLO para este Worker.
// Nunca reutilizar faro-scheduler ni faro-proxy.
const GET = new Set(["/", "/admin.css", "/admin.js", "/laboratorio.js", "/api/resumen", "/api/laboratorio/catalogo"]);
const POST = "/api/laboratorio/simular";
const limit = 16384;
function fail(status) {
  return new Response("Acceso no disponible", {status, headers:{"Cache-Control":"no-store","Content-Type":"text/plain; charset=utf-8"}});
}
async function boundedBody(request) {
  if (!request.body) return null;
  const reader = request.body.getReader();
  const chunks = []; let n = 0;
  try {
    for (;;) {
      const {done,value} = await reader.read();
      if (done) break;
      n += value.byteLength;
      if (n > limit) { await reader.cancel(); return null; }
      chunks.push(value);
    }
  } finally { reader.releaseLock(); }
  if (!n) return null;
  const bytes = new Uint8Array(n); let offset = 0;
  for (const chunk of chunks) { bytes.set(chunk,offset); offset += chunk.byteLength; }
  return bytes;
}
export default {
  async fetch(request, env, ctx) {
    // No basta una cabecera aportada por el cliente: Access debe haber autenticado la invocación.
    if (!ctx?.access) return fail(403);
    const url = new URL(request.url);
    const token = request.headers.get("Cf-Access-Jwt-Assertion");
    if (!token || token.length > 8192) return fail(403);
    if (!/^[A-Za-z0-9_-]{43,128}$/.test(env.FARO_PROXY_SECRET || "") ||
        !/^https:\/\/[a-z0-9-]+\.onrender\.com$/.test(env.FARO_RENDER_ORIGIN || "")) return fail(503);
    const isPost = request.method === "POST" && url.pathname === POST;
    if (!(request.method === "GET" && GET.has(url.pathname)) && !isPost) return fail(404);
    const headers = new Headers({"Cf-Access-Jwt-Assertion":token,"X-FARO-Proxy-Secret":env.FARO_PROXY_SECRET});
    let body;
    if (isPost) {
      const type = (request.headers.get("Content-Type") || "").split(";")[0].trim().toLowerCase();
      const origin = request.headers.get("Origin");
      const declared = request.headers.get("Content-Length");
      if (origin !== url.origin) return fail(403);
      if (type !== "application/json") return fail(400);
      if (declared && (!/^\d+$/.test(declared) || Number(declared) > limit)) return fail(413);
      body = await boundedBody(request);
      if (!body) return fail(400);
      headers.set("Origin",origin); headers.set("Content-Type","application/json");
    }
    const target = new URL(env.FARO_RENDER_ORIGIN);
    target.pathname = url.pathname;
    // No reenviar cookies, cabeceras aportadas por el usuario ni parámetros arbitrarios.
    try {
      const response = await fetch(target, {method:request.method,headers,body,redirect:"manual",cache:"no-store"});
      // Nunca enviar al navegador a la URL de origen ni reenviar cookies de Render.
      if (response.status >= 300 && response.status < 400) return fail(502);
      const outHeaders = new Headers(response.headers);
      outHeaders.delete("Set-Cookie"); outHeaders.delete("Location"); outHeaders.set("Cache-Control","no-store");
      return new Response(response.body,{status:response.status,headers:outHeaders});
    } catch { return fail(503); }
  }
};
