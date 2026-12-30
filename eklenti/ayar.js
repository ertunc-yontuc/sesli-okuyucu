const kutu = document.getElementById("sunucu");
chrome.storage.sync.get({ sunucu: "https://sesli-okuyucu.onrender.com" }).then((a) => (kutu.value = a.sunucu));
document.getElementById("form").addEventListener("submit", async (e) => {
  e.preventDefault();
  await chrome.storage.sync.set({ sunucu: kutu.value.trim() });
  document.getElementById("durum").textContent = "Kaydedildi.";
});
