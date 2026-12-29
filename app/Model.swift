import Foundation

struct Olay: Codable, Hashable {
    let t: Double; let metin: String; let tur: String
    init(t: Double, metin: String, tur: String) { self.t = t; self.metin = metin; self.tur = tur }
    init(from d: Decoder) throws {
        var c = try d.unkeyedContainer()
        t = try c.decode(Double.self); metin = try c.decode(String.self); tur = try c.decode(String.self)
    }
    func encode(to e: Encoder) throws { var c = e.unkeyedContainer(); try c.encode(t); try c.encode(metin); try c.encode(tur) }
}

struct Hesap: Codable, Hashable {
    let k: String      // klasör
    let i: String      // kod, 0-A gibi
    let n: String      // isim
    let d: Int         // 0 kapalı 1 açılıyor 2 girişte 3 giriyor 4 oyunda 5 donuk
    let x: String      // durum yazısı
    let b: Double?     // oturumun ya da düşmenin başı
    let u: Double      // bugün kaç saniye oyunda
    let f: Int         // bugün düşme
    let p: [Int]       // son 12 saat, dakika çiftleri
    var z: Int? = nil  // hesap numarası, komut için
    var h: Int? = nil  // hangi CH'de (biliniyorsa)
    var o: Int? = nil  // kapalı ama açılabilir
    var oyunda: Bool { d >= 4 }
}

struct Durum: Codable, Hashable {
    let v: Int; let t: Double; let pc: String; let g: Int; let l: String; let r: Int; let c: Int
    let s: [Hesap]; let e: [Olay]
    var m: Int? = nil      // telefondan müdahale açık mı
    var cv: Cevap? = nil   // son komutun cevabı
    var zaman: Date { Date(timeIntervalSince1970: t) }
}

struct Cevap: Codable, Hashable { let t: Double; let m: String; let ok: Int }

struct Bilgisayar: Codable, Identifiable, Hashable {
    var id: String { kod }
    let kod: String
    var ad: String
    var son: Durum?
}

enum Ornek {
    static let durum: Durum = {
        let n = Date().timeIntervalSince1970
        let ad = ["Roney", "Sura", "Ninja", "Şaman", "Savaşçı"], kl = ["Mia", "Mia1", "Mia2", "Mia3", "Mia4"]
        let s: [Hesap] = (0..<10).map { i in
            let dus = 90 + (i * 137) % 480, giris = i == 6
            return Hesap(k: kl[i / 2], i: "\(i / 2)-\(i % 2 == 0 ? "A" : "B")", n: ad[i % 5] + "\(i + 1)", d: giris ? 2 : 4, x: giris ? "Girişte bekliyor" : "Oyunda", b: giris ? n - 48 : n - Double((720 - dus - 6) * 60), u: 39_000 - Double(i * 760), f: giris ? 2 : 1, p: giris ? [4, 300, 303, 719] : [i * 2, dus, dus + 6, 720], z: i, h: giris ? 0 : i % 4 + 1, o: 0)
        }
        return Durum(v: 1, t: n, pc: "Örnek", g: 1, l: "3-A Sura7 girişte, 6 sn sonra F1 basılacak", r: 74, c: 62, s: s, e: [
            Olay(t: n - 48, metin: "3-A düştü (client kapandı)", tur: "k"), Olay(t: n - 2400, metin: "1-A nöbetçiyle geri girdi, 34 sn dışarıda kaldı", tur: "y"),
            Olay(t: n - 2434, metin: "1-A düştü (girişe düştü)", tur: "k"), Olay(t: n - 9100, metin: "4-B karakter ekranında takıldı, çıkıp başka CH'den yeniden giriyor", tur: "s")], m: 1)
    }()
}

enum Bildirim {
    /// Hangi olaylar yeni? (test edilebilsin diye saf fonksiyon)
    static func yeniler(_ e: [Olay], gorulen: Set<String>, ilk: Double, hepsi: Bool) -> [Olay] {
        e.filter { $0.t >= ilk && !gorulen.contains(kimlik($0)) && (["a", "o"].contains($0.tur) || (hepsi && $0.tur == "k")) }.sorted { $0.t < $1.t }
    }
    static func kimlik(_ o: Olay) -> String { "\(Int(o.t))|" + o.metin }
}
