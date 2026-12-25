# 🖥️ haze-evalwall

[🇬🇧 English](../README.md)

Kendi yapay zekânızın testini iki terminal penceresinde canlı izlersiniz.

Bir pencerede soru, yapay zekânın ne düşündüğü, ne yaptığı, cevabı ve sonucu durur. Ötekinde soru listesi ve yapay
zekânın çalıştığı ekran kartının sıcaklığı vardır. Biten test baştan oynatılabilir.

![İki terminal penceresi: solda göstergeler ve sorular, sağda bir soru ve cevabı](images/screen.tr.png)

Resimdeki test ve sayılar uydurmadır. Aynı testi kendi bilgisayarınızda izleyebilirsiniz:
`haze-evalwall --example --language tr --name Mavi`.

## Kimin işine yarar?

- Bir yapay zekâyı kendi sorularınızla deniyor ve yalnızca puanı değil, nasıl cevap verdiğini görmek istiyorsanız
- Testi kaydediyor ya da birine gösteriyor, özel bilgiler gizlensin istiyorsanız
- Yapay zekânızın iki hâlini karşılaştırıyorsanız

haze-evalwall testi yalnızca gösterir. Soruları sormak ve cevaplara not vermek sizin testinizin işidir.

## Kurulum

Python 3.11 ya da üstü ve [git](https://git-scm.com) yeter, başka bir şey gerekmez:

```sh
pip install "haze-evalwall @ git+https://github.com/yarimbyte/haze-evalwall@v0.1.1"
haze-evalwall --example --language tr
```

## Kendi testinizi izleyin

1. Testiniz bir kayıt yazsın. Bu örnek [examples/my_test.py](../examples/my_test.py) dosyasında. `TEST` içindeki soruları ve
   cevapları elle kendinize göre değiştirin, `my_ai` içine kendi yapay zekânızı koyun:

   ```python
   import time

   from haze_evalwall import Record

   # Your questions, each with a word the right answer has in it. Change them by hand.
   TEST = {
       "sum": ("What is 17 times 24?", "408"),
       "capital": ("What is the capital of Australia?", "Canberra"),
       "days": ("How many days does a leap year have?", "366"),
       "planet": ("Which planet is closest to the sun?", "Mercury"),
   }


   def my_ai(question):
       time.sleep(5)  # your AI thinks here
       return "I think it is 408."


   with Record("run.jsonl", [{"id": id, "text": question} for id, (question, _) in TEST.items()]) as record:
       for id, (question, expected) in TEST.items():
           record.ask(id)
           answer = my_ai(question)
           record.answer(id, answer)
           record.result(id, "right" if expected in answer else "wrong")
   ```

2. Aynı klasörde ekranı açın. Test başlayana kadar bekler:

   ```sh
   haze-evalwall run.jsonl --language tr
   ```

3. Testinizi başka bir terminalde başlatın.

Yapay zekânız ne düşündüğünü ve hangi araçları kullandığını söylüyorsa onları da verin, ekranda görünür:
`record.answer(id, answer, thought="...", steps=[{"tool": "weather"}])`.

Testiniz Python değilse de olur. Kayıt, beş çeşit satırı olan bir metin dosyasıdır: [docs/format.md](format.md) (İngilizce).

## Başka neler yapar

| Komut | Ne yapar |
|---|---|
| `haze-evalwall run.jsonl --replay` | Biten testi baştan oynatır |
| `haze-evalwall run.jsonl --question 3` | Üçüncü soruyu gösterir ve orada kalır |
| `haze-evalwall --arm Eski a.jsonl --arm Yeni b.jsonl` | Aynı soruların iki testini karşılaştırır |
| `haze-evalwall run.jsonl --language tr --name Mavi` | Türkçe yazılar ve yapay zekânızın adı |
| `haze-evalwall run.jsonl --settings screen.toml` | Kendi yazılarınız, sonuçlarınız ve [gizlenecek kelimeler](settings.md) (İngilizce) |
| `haze-evalwall run.jsonl --screen 2` | Soldan ikinci ekranda açılır |
| `haze-evalwall run.jsonl --gauges-ssh sunucum` | Yapay zekânın çalıştığı bilgisayarın göstergelerini gösterir |

Pencereler sıradan penceredir: aşağı indirilir, taşınır, boyutlandırılır, kapatılır. Birini taşıyınca öteki de gelir,
birini kapatınca ikisi de kapanır. Esc de kapatır.

## Nerede ne çalışır

| | Windows | Mac, Linux |
|---|---|---|
| İki pencereli ekran | Var, Windows 11'de denendi | Yok |
| `Record` ile kayıt yazma | Var | Var |

Göstergeler, NVIDIA kartlı bir Linux bilgisayardan SSH ile okunur. SSH anahtarınız o bilgisayarı şifre sormadan açmalı,
orada `nvidia-smi` kurulu olmalı. Windows bilgisayarın kendi kartı ve başka marka kartlar okunmaz; sol pencere o zaman
"ölçülmedi" der.

## Bilmekte fayda var

- **Özel bilgi biçiminden ya da sizin listenizden tanınır.** Dosya yolları, e-posta ve ağ adresleri, birçok telefon
  numarası `•••` olur. Listede olmayan bir ad görünür; ekranı başkasına göstermeden önce
  [neyin gizleneceğini yazın](settings.md#what-is-hidden).
- Kaydın kendisinde her şey olduğu gibi durur. Ona test veriniz gibi davranın.
- Bilgisayarınızdan dışarı bir şey çıkmaz. İki pencere verisini yalnızca kendi bilgisayarınızın ulaştığı bir porttan alır.
- Testiniz ekrana bağlı değildir. Ekranı geç açsanız da kapatsanız da test sürer.

Bu ekranı kendi asistanımızın testleri için yaptık.

Kodu yapay zekâ yardımıyla yazdık.

## Katkı

Değişikliğin nasıl girdiği [CONTRIBUTING.md](../CONTRIBUTING.md), güvenlik sorununun nasıl bildirileceği
[SECURITY.md](../SECURITY.md), nelerin değiştiği [CHANGELOG.md](../CHANGELOG.md) dosyasında (İngilizce).
[Apache License 2.0](../LICENSE) ile lisanslıdır.

Başka projeler ve videolar: [yarimbyte](https://github.com/yarimbyte) · [YouTube](https://www.youtube.com/@yarimbyte) · [Instagram](https://www.instagram.com/yarimbyte)
