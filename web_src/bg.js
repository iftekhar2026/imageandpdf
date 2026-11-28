// Runs inside the app's hidden QtWebEngine page. All assets come from the app's own
// 127.0.0.1 server -- no CDN, no remote upload.
import removeBackground from "@imgly/background-removal";

const base = location.origin;
const post = (path, body) =>
  fetch(`${base}${path}`, { method: "POST", body }).catch(() => {});

window.__ready = true;

window.runJob = async function (id, model) {
  try {
    const src = await (await fetch(`${base}/job/${id}/input`)).blob();
    const out = await removeBackground(src, {
      publicPath: `${base}/data/`,
      model: model || "medium",
      device: "cpu",
      proxyToWorker: false,          // ORT worker cannot resolve blob wasm paths; run in the hidden page instead
      debug: false,
      output: { format: "image/png", quality: 1 },
      progress: (key, current, total) => {          // must return void (library validates this)
        post(`/job/${id}/progress`, JSON.stringify({ key, current, total }));
      },
    });
    await post(`/job/${id}/result`, out);
  } catch (e) {
    await post(`/job/${id}/error`, String((e && e.message) || e));
  }
};
