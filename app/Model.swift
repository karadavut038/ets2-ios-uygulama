import Foundation
import SwiftUI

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
    var oyunda: Bool { d >= 4 }
}

struct Durum: Codable, Hashable {
    let v: Int; let t: Double; let pc: String; let g: Int; let l: String; let r: Int; let c: Int
    let s: [Hesap]; let e: [Olay]
    var zaman: Date { Date(timeIntervalSince1970: t) }
}

struct Bilgisayar: Codable, Identifiable, Hashable {
    var id: String { kod }
    let kod: String
    var ad: String
    var son: Durum?
}

@MainActor
final class Depo: ObservableObject {
    static let sunucu = "https://ntfy.sh/"
    @Published var liste: [Bilgisayar] = []
    @Published var secili: String = ""
    @Published var soruluyor = false
    @Published var hata: String?
    @Published var ornek = false
    private var dinle: Task<Void, Never>?
    private var tekrar: Task<Void, Never>?
    private var sonSoru = Date.distantPast
    private var acik = false

    init() {
        if let d = UserDefaults.standard.data(forKey: "bilgisayarlar"), let l = try? JSONDecoder().decode([Bilgisayar].self, from: d) { liste = l }
        secili = UserDefaults.standard.string(forKey: "secili") ?? liste.first?.kod ?? ""
        if !liste.contains(where: { $0.kod == secili }) { secili = liste.first?.kod ?? "" }
        if ProcessInfo.processInfo.arguments.contains("-ornek") { ornek = true }
    }

    var simdiki: Bilgisayar? { liste.first { $0.kod == secili } }
    var durum: Durum? { ornek ? Ornek.durum : simdiki?.son }

    private func kaydet() {
        if let d = try? JSONEncoder().encode(liste) { UserDefaults.standard.set(d, forKey: "bilgisayarlar") }
        UserDefaults.standard.set(secili, forKey: "secili")
    }

    @discardableResult
    func ekle(_ girdi: String) -> Bool {
        guard let k = Kilit.temiz(girdi) else { return false }
        if !liste.contains(where: { $0.kod == k }) { liste.append(Bilgisayar(kod: k, ad: "Bilgisayar", son: nil)) }
        ornek = false; sec(k); return true
    }
    func sil(_ k: String) { liste.removeAll { $0.kod == k }; if secili == k { secili = liste.first?.kod ?? "" }; kaydet(); baslat() }
    func sec(_ k: String) { secili = k; hata = nil; kaydet(); baslat() }

    func baslat() {
        acik = true; dinle?.cancel(); tekrar?.cancel(); soruluyor = false
        guard !ornek, let pc = simdiki else { return }
        let kod = pc.kod
        dinle = Task { await self.dinleyici(kod) }
        tekrar = Task {
            try? await Task.sleep(nanoseconds: 700_000_000)
            while !Task.isCancelled { await self.sor(kod); try? await Task.sleep(nanoseconds: 60_000_000_000) }
        }
    }
    func durdur() { acik = false; dinle?.cancel(); tekrar?.cancel(); soruluyor = false }

    func yenile() async {
        guard !ornek, let pc = simdiki else { return }
        await sor(pc.kod, elle: true)
        for _ in 0..<40 { if !soruluyor || Task.isCancelled { return }; try? await Task.sleep(nanoseconds: 200_000_000) }
    }

    private func sor(_ kod: String, elle: Bool = false) async {
        if elle && Date().timeIntervalSince(sonSoru) < 4 { return }
        let k = Kilit(kod: kod); sonSoru = Date()
        guard let g = k.kapat(yon: 2, "{\"t\":\(Int64(Date().timeIntervalSince1970 * 1000))}"), let u = URL(string: Depo.sunucu + k.konu + "-s") else { return }
        soruluyor = true; let soru = sonSoru
        var r = URLRequest(url: u, timeoutInterval: 15); r.httpMethod = "POST"; r.httpBody = Data(g.utf8); r.setValue("no", forHTTPHeaderField: "Cache"); r.setValue("no", forHTTPHeaderField: "Firebase")
        do {
            let (_, y) = try await URLSession.shared.data(for: r)
            if (y as? HTTPURLResponse)?.statusCode == 429 { hata = "Bugünlük mesaj sınırı doldu, birkaç saat sonra düzelir."; soruluyor = false; return }
            hata = nil
        } catch { if !(error is CancellationError) && !Task.isCancelled { hata = "Telefonun internete ulaşamıyor." }; soruluyor = false; return }
        Task { try? await Task.sleep(nanoseconds: 12_000_000_000); if self.soruluyor && self.sonSoru == soru { self.soruluyor = false } }
    }

    private struct Satir: Decodable { let id: String; let event: String; let message: String? }

    private func dinleyici(_ kod: String) async {
        let k = Kilit(kod: kod); var since = "12h"; var bekle: UInt64 = 1
        while !Task.isCancelled {
            if let u = URL(string: Depo.sunucu + k.konu + "-d/json?since=" + since) {
                do {
                    var r = URLRequest(url: u, timeoutInterval: 120); r.cachePolicy = .reloadIgnoringLocalCacheData
                    let (akis, _) = try await URLSession.shared.bytes(for: r)
                    for try await l in akis.lines {
                        bekle = 1
                        guard let s = try? JSONDecoder().decode(Satir.self, from: Data(l.utf8)), s.event == "message", let m = s.message else { continue }
                        since = s.id
                        guard let t = k.ac(yon: 1, m), let d = try? JSONDecoder().decode(Durum.self, from: Data(t.utf8)) else { continue }
                        al(kod, d)
                    }
                } catch { }
            }
            if Task.isCancelled { return }
            try? await Task.sleep(nanoseconds: bekle * 1_000_000_000); bekle = min(30, bekle * 2)
        }
    }

    private func al(_ kod: String, _ d: Durum) {
        guard let i = liste.firstIndex(where: { $0.kod == kod }) else { return }
        if let e = liste[i].son, e.t > d.t { return }
        liste[i].son = d; liste[i].ad = d.pc.isEmpty ? "Bilgisayar" : d.pc
        if d.t >= sonSoru.timeIntervalSince1970 - 20 { soruluyor = false }
        kaydet()
    }
}

enum Ornek {
    static let durum: Durum = {
        let n = Date().timeIntervalSince1970
        let ad = ["Roney", "Sura", "Ninja", "Şaman", "Savaşçı"], kl = ["Mia", "Mia1", "Mia2", "Mia3", "Mia4"]
        let s: [Hesap] = (0..<10).map { i in
            let dus = 90 + (i * 137) % 480, giris = i == 6
            return Hesap(k: kl[i / 2], i: "\(i / 2)-\(i % 2 == 0 ? "A" : "B")", n: ad[i % 5] + "\(i + 1)", d: giris ? 2 : 4, x: giris ? "Girişte bekliyor" : "Oyunda", b: giris ? n - 48 : n - Double((720 - dus - 6) * 60), u: 39_000 - Double(i * 760), f: giris ? 2 : 1, p: giris ? [4, 300, 303, 719] : [i * 2, dus, dus + 6, 720])
        }
        return Durum(v: 1, t: n, pc: "Örnek", g: 1, l: "3-A Sura7 girişte, 6 sn sonra F1 basılacak", r: 74, c: 62, s: s, e: [
            Olay(t: n - 48, metin: "3-A düştü (client kapandı)", tur: "k"), Olay(t: n - 2400, metin: "1-A nöbetçiyle geri girdi, 34 sn dışarıda kaldı", tur: "y"),
            Olay(t: n - 2434, metin: "1-A düştü (girişe düştü)", tur: "k"), Olay(t: n - 9100, metin: "4-B karakter ekranında takıldı, çıkıp başka CH'den yeniden giriyor", tur: "s")])
    }()
}
