// Bridge for the ShopWise website shown in the main window. It can only switch the screen
// assistant on and off and read whether it is running; it never sees screen text or images.
// The main process also checks that each call comes from the ShopWise site.
const { contextBridge, ipcRenderer } = require("electron");

contextBridge.exposeInMainWorld("shopwiseDesktop", {
  isDesktop: true,
  platform: process.platform,
  getAssistant: () => ipcRenderer.invoke("web:assistant-state"),
  onAssistant: (cb) => {
    const listener = (_e, s) => cb(s);
    ipcRenderer.on("assistant-state", listener);
    return () => ipcRenderer.removeListener("assistant-state", listener);
  },
  startAssistant: (identity) => ipcRenderer.invoke("web:assistant-start", identity),
  pauseAssistant: () => ipcRenderer.invoke("web:assistant-pause"),
  resumeAssistant: () => ipcRenderer.invoke("web:assistant-resume"),
  stopAssistant: () => ipcRenderer.invoke("web:assistant-stop"),
});

// The bundled welcome screen (a local file) only needs "try again" and "quit".
if (location.protocol === "file:") {
  contextBridge.exposeInMainWorld("shopwise", {
    retryWeb: () => ipcRenderer.invoke("app:retry-web"),
    quit: () => ipcRenderer.invoke("app:quit"),
  });
}
