(function () {
  if (typeof window === "undefined" || window.__voiceAgentWidgetLoaded) return;
  window.__voiceAgentWidgetLoaded = true;

  var script =
    document.currentScript ||
    document.querySelector('script[data-agent-key][src*="widget.js"]');
  if (!script) return;

  var agentKey = script.getAttribute("data-agent-key");
  if (!agentKey) return;

  var origin = new URL(script.src, window.location.href).origin;
  var position = script.getAttribute("data-position") === "bottom-left" ? "left" : "right";
  var accent = script.getAttribute("data-accent") || "#111827";

  var container = document.createElement("div");
  container.style.position = "fixed";
  container.style.bottom = "20px";
  container.style[position] = "20px";
  container.style.zIndex = "2147483000";
  container.style.fontFamily =
    "ui-sans-serif, system-ui, -apple-system, BlinkMacSystemFont, sans-serif";

  var panel = document.createElement("div");
  panel.style.display = "none";
  panel.style.width = "380px";
  panel.style.maxWidth = "calc(100vw - 24px)";
  panel.style.height = "600px";
  panel.style.maxHeight = "calc(100vh - 96px)";
  panel.style.marginBottom = "12px";
  panel.style.borderRadius = "16px";
  panel.style.overflow = "hidden";
  panel.style.border = "1px solid #e5e7eb";
  panel.style.boxShadow = "0 20px 50px rgba(0, 0, 0, 0.16)";
  panel.style.background = "#ffffff";

  var iframe = document.createElement("iframe");
  iframe.title = "AI Assistant Widget";
  iframe.allow = "microphone; autoplay; clipboard-write";
  iframe.style.width = "100%";
  iframe.style.height = "100%";
  iframe.style.border = "0";
  iframe.src = origin + "/embed/" + encodeURIComponent(agentKey);
  panel.appendChild(iframe);

  var button = document.createElement("button");
  button.type = "button";
  button.setAttribute("aria-label", "Open AI Assistant");
  button.style.display = "flex";
  button.style.alignItems = "center";
  button.style.justifyContent = "center";
  button.style.width = "56px";
  button.style.height = "56px";
  button.style.borderRadius = "9999px";
  button.style.border = "none";
  button.style.cursor = "pointer";
  button.style.background = accent;
  button.style.color = "#ffffff";
  button.style.boxShadow = "0 10px 25px rgba(0, 0, 0, 0.18)";
  button.style.marginLeft = position === "right" ? "auto" : "0";
  button.innerHTML =
    '<svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"></path></svg>';

  var open = false;
  button.addEventListener("click", function () {
    open = !open;
    panel.style.display = open ? "block" : "none";
  });

  container.appendChild(panel);
  container.appendChild(button);
  document.body.appendChild(container);
})();
