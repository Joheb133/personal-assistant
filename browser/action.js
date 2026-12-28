// No host permissions or idle tab listeners. Only activation grants access.
chrome.action.onClicked.addListener(async (tab) => {
  try {
    if (!tab.id || tab.incognito || !/^https?:/.test(tab.url || "")) return;
    await chrome.scripting.executeScript({
      target: { tabId: tab.id },
      files: ["source.js"],
    });
    await chrome.windows.create({
      url: chrome.runtime.getURL("panel.html#" + tab.id),
      type: "popup",
      width: 420,
      height: 655,
      focused: true,
    });
  } catch {
    await chrome.action.setBadgeText({ tabId: tab.id, text: "!" });
  }
});
