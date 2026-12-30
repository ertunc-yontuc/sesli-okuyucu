# Sesli Web Okuyucu

Görme engelli kullanıcılar için yapay zekâ destekli web erişilebilirlik ve sesli asistan aracı.
Kullanıcı yalnızca bir site adresi verir; sistem sayfayı tarar, metni özetler, görselleri betimler,
hepsini sesli okur ve sayfa hakkında sesli soru-cevaba izin verir.

## Mimari

```
Tarayıcı (static/)                    Sunucu (app/, FastAPI)                 Dış servisler
──────────────────                    ──────────────────────                 ─────────────
URL gir ───────────── POST /api/analiz ──► Redis'te var mı? ──evet──► anında dön
                                           │ hayır
                                           ├─ scraper.py  (Beautiful Soup) ── metin + <img>
                                           ├─ ai.summarize ──────────────────► Gemini ya da OpenAI
                                           ├─ vision.analyze_image ──────────► Google Cloud Vision (anahtar varsa)
                                           ├─ ai.describe_image ─────────────► Gemini ya da OpenAI
                                           │  (Vision yoksa görseller tek istekte doğrudan Gemini'ye gösterilir)
                                           └─ Redis'e 3 saat (10800 sn) yaz
Seslendir ─────────── POST /api/seslendir ─► speech.text_to_speech ───────────► Azure TTS (tr-TR-EmelNeural)
Space basılı (WAV) ── POST /api/dinle ─────► speech.speech_to_text ───────────► Azure STT
Soru metni ────────── POST /api/sor ───────► ai.answer (özet + metin + görseller) ► Gemini ya da OpenAI
```

| Dosya | Görevi |
|---|---|
| `app/main.py` | API uç noktaları, akışın yönetimi, paralel görsel işleme |
| `app/scraper.py` | Beautiful Soup ile metin ve görsel çıkarma, yerel ağ koruması |
| `app/ai.py` | Gemini ya da OpenAI ile özet, görsel betimleme ve soru-cevap |
| `app/vision.py` | Google Cloud Vision ile etiket, nesne ve yazı tespiti |
| `app/speech.py` | Azure Speech ile metin↔ses dönüşümü |
| `app/rag.py` | Uzun sayfada soruya en yakın bölümleri bulma (BM25) |
| `app/pdf.py` | PDF belgelerinden metin çıkarma |
| `app/tarayici.py` | İçeriğini JavaScript ile yükleyen siteleri görünmez tarayıcıda açma (isteğe bağlı) |
| `app/search.py` | Konu yazılınca Vikipedi'de arama |
| `app/sinir.py` | Dakikalık kullanım sınırı |
| `app/ornekler.py` | Ana sayfadaki örnekleri önceden hazırlama |
| `eklenti/` | Açık sayfayı tek tuşla okutan tarayıcı eklentisi |
| `testler/` | Otomatik testler ve soru-cevap başarı ölçümü |
| `app/cache.py` | Redis önbelleği (Redis yoksa bellek içi yedek) |
| `static/` | Erişilebilir arayüz: büyük yazı, yüksek kontrast, klavye kısayolları |

## Bilgisayarda çalıştırma (en kolay yol)

`baslat.bat` dosyasına çift tıklayın. İlk açılışta sanal ortamı ve kütüphaneleri kurar, `.env` dosyası
yoksa oluşturup Not Defteri'nde açar. Sonra sunucuyu başlatıp tarayıcıda `http://localhost:8000`
adresini açar. Kapatmak için siyah pencereyi kapatın.

## Bilgisayarda elle kurulum

1. Python 3.10 veya üstünü kurun (kurarken "Add python.exe to PATH" kutusunu işaretleyin).
2. Proje klasöründe:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env
```

3. `.env` dosyasına API anahtarlarınızı yazın (aşağıdaki "Ücretsiz anahtarlar" bölümüne bakın).
4. (İsteğe bağlı) Redis: Docker varsa `docker run -d -p 6379:6379 redis`. Redis yoksa uygulama aynı
   3 saatlik süreyle bellek içi önbellek kullanır.
5. Çalıştırın:

```powershell
uvicorn app.main:app --reload
```

6. Tarayıcıda `http://localhost:8000` adresini açın (mikrofon için Chrome veya Edge önerilir).

## Ücretsiz anahtarlar (öğrenciler için)

| Servis | Nereden | Kart |
|---|---|---|
| Yapay zekâ | [Google AI Studio](https://aistudio.google.com) > API Keys > Create API key → `.env` içinde `GEMINI_API_KEY` | Gerekmez |
| Ses | [Azure for Students](https://azure.microsoft.com/free/students) > Speech kaynağı, **Free F0** katmanı → `AZURE_SPEECH_KEY` | Gerekmez |

Gemini'nin ücretsiz katmanında günlük istek sınırı vardır; güncel sınır AI Studio'daki **Rate Limit**
sayfasında görünür. Uygulama her sayfa için yalnızca iki istek yapar (özet + tüm görseller tek seferde),
aynı sayfa 3 saat içinde tekrar açılırsa hiç istek yapmaz.

## Kullanım

- Adres kutusuna site linkini yazıp **Enter**'a basın. Özet ve görsel betimlemeleri sesli okunur.
- **Boşluk** tuşunu basılı tutup sorunuzu söyleyin, bırakınca yanıt sesli gelir.
- **Esc** okumayı durdurur, **T** özeti, **G** görselleri tekrar okur, **U** adres kutusuna gider.
- Aynı site 3 saat içinde tekrar istenirse sonuç önbellekten anında gelir.

- Siteye girince **kullanım rehberi** açılır ve kısayolları sesle anlatır. **Enter** anlatımı başlatır, **Esc** siteye
  geçer, **R** rehberi yeniden açar. Metinleri değiştirince ses kayıtları `python -m app.rehber_sesi` ile yenilenir.
- Edge'de doğal Türkçe sesler (Emel, Ahmet) kendiliğinden kullanılır; alttaki kutudan değiştirilebilir. İnternet
  kesilirse yerel sese geçilir. İnternetteki sürümde Chrome ve Firefox, doğal sesi kendi içinde üretir
  (`static/ses/`): model ilk açılışta bir kez iner (yaklaşık 75 MB). Telefonda yalnızca kutudan seçilirse iner.
- **D** ya da "Dinleme modu" okunan metni tam ekranda gösterir; o anki kelime Braille noktalarıyla da yazılır.
- **K** ya da "Görmeden dene" ekranı karartır, sayfa yalnızca sesle takip edilir. **Esc** ekranı açar.
- **Y** ya da "PDF seçin" düğmesi bilgisayardan PDF okutur (en fazla 10 MB). Dosya diske yazılmaz.

## Tarayıcı eklentisi

1. Edge'de `edge://extensions`, Chrome'da `chrome://extensions` adresini açın.
2. **Geliştirici modu**nu açıp **Paketlenmemiş öğe yükle**'ye basın ve `eklenti` klasörünü seçin.
3. Okunacak sayfadayken **Alt+Shift+O**'ya basın. Açılan sekmede **Enter** okumayı başlatır.

Eklenti internetteki siteyi açar. Bilgisayardaki uygulamayı açması için eklentinin seçeneklerine
`http://localhost:8000` yazın.

## Testler

```powershell
pip install -r requirements-bilgisayar.txt
python -m pytest testler                  # yapay zekâ ve internet gerektirmez
python testler/basari_olc.py getirme      # doğru bölüm bulunuyor mu (modele istek gitmez)
python testler/basari_olc.py              # 30 soruda eski ve yeni yöntem (yaklaşık 60 istek)
```

## Anahtar yoksa ne olur?

| Eksik anahtar | Yedek davranış |
|---|---|
| Gemini ve OpenAI | Özet olarak sayfanın ilk cümleleri okunur; soru-cevap çalışmaz |
| Azure Speech | Tarayıcının kendi Türkçe sesi ve konuşma tanıması kullanılır |
| Google Vision | Görselleri Gemini (ya da OpenAI) doğrudan betimler; o da yoksa sitenin `alt` metni okunur |
