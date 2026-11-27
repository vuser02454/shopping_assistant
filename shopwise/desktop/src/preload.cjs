// The only bridge between the UI and the main process. No Node access in the windows.
const { contextBridge, ipcRenderer } = require("electron");

contextBridge.exposeInMainWorld("shopwise", {
  getState: () => ipcRenderer.invoke("state:get"),
  onState: (cb) => ipcRenderer.on("state", (_e, s) => cb(s)),
  requestPermission: () => ipcRenderer.invoke("permission:request"),
  openPermissionSettings: () => ipcRenderer.invoke("permission:settings"),
  relaunch: () => ipcRenderer.invoke("app:relaunch"),
  finishOnboarding: () => ipcRenderer.invoke("onboarding:finish"),
  start: () => ipcRenderer.invoke("watch:start"),
  stop: () => ipcRenderer.invoke("watch:stop"),
  setExpanded: (v) => ipcRenderer.invoke("panel:expand", v),
  confirm: (record) => ipcRenderer.invoke("detection:confirm", record),
  dismiss: () => ipcRenderer.invoke("detection:dismiss"),
  undo: () => ipcRenderer.invoke("detection:undo"),
  edit: () => ipcRenderer.invoke("detection:edit"),
  setAutoSave: (v) => ipcRenderer.invoke("settings:auto-save", v),
  list: (action) => ipcRenderer.invoke("detections:list", action),
  resolve: (id, decision, price) => ipcRenderer.invoke("detection:resolve", id, decision, price),
  decideRecurring: (id, decision) => ipcRenderer.invoke("recurring:decide", id, decision),
  refreshOverview: () => ipcRenderer.invoke("overview:refresh"),
  openDashboard: (section) => ipcRenderer.invoke("app:open-dashboard", section),
  demoCustomers: () => ipcRenderer.invoke("customers:demo"),
  setCustomer: (id) => ipcRenderer.invoke("customers:set", id),
  openShopWise: () => ipcRenderer.invoke("app:open-web"),
  retryWeb: () => ipcRenderer.invoke("app:retry-web"),
  quit: () => ipcRenderer.invoke("app:quit"),
});
