// Eklenti düğmesine ya da Alt+Shift+O'ya basılınca açık sayfanın adresini Sesli Okuyucu'ya gönderir.
const VARSAYILAN = "https://sesli-okuyucu.onrender.com";

async function oku(adres, sekme) {
  if (!/^https?:\/\//i.test(adres || "")) {
    // Yeni sekme, ayarlar gibi tarayıcı sayfaları okunamaz
    chrome.action.setBadgeText({ text: "!", tabId: sekme?.id });
    chrome.action.setTitle({ title: "Bu sayfa okunamaz. Bir web sitesi açın.", tabId: sekme?.id });
    return;
  }
  const { sunucu } = await chrome.storage.sync.get({ sunucu: VARSAYILAN });
  const hedef = new URL(sunucu);
  hedef.searchParams.set("url", adres);
  hedef.searchParams.set("oku", "1");
  chrome.tabs.create({ url: hedef.href, index: sekme ? sekme.index + 1 : undefined });
}

chrome.action.onClicked.addListener((sekme) => oku(sekme.url, sekme));

chrome.runtime.onInstalled.addListener(() => {
  chrome.contextMenus.create({ id: "baglanti", title: "Bu bağlantıyı sesli oku", contexts: ["link"] });
});
chrome.contextMenus.onClicked.addListener((bilgi, sekme) => oku(bilgi.linkUrl, sekme));
