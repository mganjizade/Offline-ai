(() => {
  "use strict";
  const send = window.fetch.bind(window);
  const local = async (path, data, signal) => {
    const response = await send("/_offline/" + path, {
      method: "POST", signal, body: JSON.stringify(data),
      headers: {"Content-Type": "application/json", "X-Offline-AI": "1"}
    });
    if (!response.ok) throw new Error("Offline AI " + response.status);
    return response.json();
  };

  function element(tag, text, style) {
    const node = document.createElement(tag);
    node.textContent = text;
    node.style.cssText = style;
    return node;
  }

  function consent(query, signal) {
    return new Promise(resolve => {
      const dialog = element("dialog", "", "margin:auto;position:fixed;inset:0;background:#f8fbfb;color:#142d37;border:1px solid #bed8d5;border-radius:20px;padding:24px;width:min(460px,90vw);box-shadow:0 12px 70px #112c3955;font:15px/1.9 sans-serif");
      dialog.dir = "rtl";
      dialog.id = "offline-search-consent";
      const text = element("p", query, "unicode-bidi:plaintext;overflow-wrap:anywhere;white-space:pre-wrap;padding:14px;background:#e6f3f1;border-radius:10px;margin:12px 0");
      text.dir = "auto";
      const css = "cursor:pointer;padding:7px 18px;border-radius:10px;margin:14px 0 0 10px;";
      const cancel = element("button", "لغو", css + "background:#e2ebef");
      const yes = element("button", "جست‌وجو", css + "background:#087e76;color:white");
      dialog.append(element("strong", "اجازهٔ جست‌وجوی اینترنتی", "font-size:19px"), text,
        element("p", "فقط همین عبارت یک بار به DuckDuckGo فرستاده می‌شود. اگر اطلاعات خصوصی دارد، لغو کنید.", "font-size:14px"),
        cancel, yes);
      const stop = () => dialog.close("no");
      cancel.onclick = stop;
      yes.onclick = () => dialog.close("yes");
      dialog.onclose = () => {
        signal.removeEventListener("abort", stop);
        dialog.remove();
        resolve(dialog.returnValue === "yes");
      };
      document.body.append(dialog);
      dialog.showModal();
      cancel.focus();
      signal.addEventListener("abort", stop, {once:true});
      if (signal.aborted) stop();
    });
  }

  function notice(note) {
    document.getElementById("offline-search-info")?.remove();
    const box = element("aside", "", "position:fixed;top:15px;right:15px;z-index:2147483647;width:min(440px,93vw);max-height:38vh;overflow:auto;background:#153640;color:white;padding:14px;border-radius:14px;font:14px/1.8 sans-serif;box-shadow:0 10px 40px #0003");
    box.dir = "rtl";
    box.id = "offline-search-info";
    const close = element("button", "بستن", "cursor:pointer;float:left;color:#9bead9");
    close.onclick = () => box.remove();
    box.append(close,element("div",note,"overflow-wrap:anywhere;white-space:pre-wrap;unicode-bidi:plaintext"));
    document.body.append(box);
    setTimeout(() => box.remove(), 22000);
  }

  window.fetch = async function(input, init) {
    const url = new URL(input instanceof Request ? input.url : input, location.href);
    if (url.origin !== location.origin || !/\/chat\/completions\/?$/.test(url.pathname))
      return send(input, init);
    const req = new Request(input, init);
    let data;
    try { data = await req.clone().json(); } catch { return send(req); }
    const last = data.messages?.at(-1);
    if (last?.role !== "user" || !data.model || data.stream === false) return send(req);
    const parts = Array.isArray(last.content) ? last.content.filter(p => p.type === "text") : [];
    const message = parts.length ? parts.at(-1).text : last.content;
    if (typeof message !== "string" || !message.trim() || message.length > 5000) return send(req);
    let context = "No web search was completed. Do not claim current prices or live results.";
    try {
      const plan = await local("propose", {message,model:data.model}, req.signal);
      if (plan.error) notice(plan.error);
      else if (!plan.token) return send(req);
      else {
        const yes = await consent(plan.query, req.signal);
        const result = await local("decide", {token:plan.token,yes}, req.signal);
        notice(result.note);
        context = result.context;
      }
    } catch (e) {
      if (req.signal.aborted) throw e;
      notice("ارتباط با ابزار جست‌وجو برقرار نشد.");
    }
    const enriched = context + "\n\nUser request:\n" + message;
    if (parts.length) parts.at(-1).text = enriched;
    else last.content = enriched;
    return send(new Request(req, {body:JSON.stringify(data)}));
  };
})();
