import Foundation
import SwiftUI

@MainActor
final class Depo: ObservableObject {
    static let sunucu = "https://ntfy.sh/"
    @Published var liste: [Bilgisayar] = []
    @Published var secili: String = ""
    @Published var soruluyor = false
    @Published var hata: String?
    @Published var ornek = false
    @Published var mesaj: Mesaj?
    @Published var nobet: Bool { didSet { UserDefaults.standard.set(nobet, forKey: "nobet"); Nobet.tek.ayarla(nobet) } }
    @Published var herDusme: Bool { didSet { UserDefaults.standard.set(herDusme, forKey: "herDusme") } }
    struct Mesaj: Equatable { let metin: String; let tur: Int } // 0 bekliyor 1 oldu 2 olmadı
    private var bekleyen: Int64 = 0
    private var dinleyenler: [String: Task<Void, Never>] = [:]
    private var tekrar: Task<Void, Never>?
    private var sonSoru = Date.distantPast

    init() {
        nobet = UserDefaults.standard.object(forKey: "nobet") as? Bool ?? true
        herDusme = UserDefaults.standard.object(forKey: "herDusme") as? Bool ?? true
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
    func sil(_ k: String) { dinleyenler[k]?.cancel(); dinleyenler[k] = nil; liste.removeAll { $0.kod == k }; if secili == k { secili = liste.first?.kod ?? "" }; kaydet(); baslat() }
    func sec(_ k: String) { secili = k; hata = nil; kaydet(); baslat() }

    /// Ekran açılınca: bütün bilgisayarları dinle, seçili olana sor.
    func baslat() {
        tekrar?.cancel(); soruluyor = false
        guard !ornek else { return }
        dinleyicileriKur(yeniden: true)
        if !liste.isEmpty { Nobet.tek.ayarla(nobet) }
        guard let kod = simdiki?.kod else { return }
        tekrar = Task {
            try? await Task.sleep(nanoseconds: 700_000_000)
            while !Task.isCancelled { await self.sor(kod); try? await Task.sleep(nanoseconds: 60_000_000_000) }
        }
    }
    private func dinleyicileriKur(yeniden: Bool) {
        for p in liste where yeniden || dinleyenler[p.kod] == nil { dinleyenler[p.kod]?.cancel(); let k = p.kod; dinleyenler[k] = Task { await self.dinleyici(k) } }
    }
    /// Arkaya geçince: nöbet açıksa dinlemeye devam, sormayı bırak.
    func arkaya() {
        tekrar?.cancel(); soruluyor = false
        if nobet && !liste.isEmpty { Nobet.tek.surdur(); return }
        dinleyenler.values.forEach { $0.cancel() }; dinleyenler = [:]
    }
    /// iOS uygulamayı kısa süreliğine uyandırınca
    func kisaBak() async { dinleyicileriKur(yeniden: true); try? await Task.sleep(nanoseconds: 12_000_000_000) }

    func komut(_ c: String, _ v: Int = 0) {
        if ornek { mesaj = Mesaj(metin: "Örnekte komut çalışmaz", tur: 2); mesajSil(); return }
        guard let kod = simdiki?.kod else { return }
        let t = Int64(Date().timeIntervalSince1970 * 1000); bekleyen = t; mesaj = Mesaj(metin: "Bilgisayara gönderiliyor", tur: 0)
        Task {
            let k = Kilit(kod: kod)
            guard let g = k.kapat(yon: 2, "{\"t\":\(t),\"c\":\"\(c)\",\"v\":\(v)}"), await gonder(k, g, sakla: true) else { if self.bekleyen == t { self.bekleyen = 0; self.mesaj = Mesaj(metin: self.hata ?? "Gönderilemedi", tur: 2); self.mesajSil() }; return }
            try? await Task.sleep(nanoseconds: 20_000_000_000)
            if self.bekleyen == t { self.bekleyen = 0; self.mesaj = Mesaj(metin: "Bilgisayardan cevap gelmedi, kapalı olabilir", tur: 2); self.mesajSil() }
        }
    }
    private func mesajSil() { let m = mesaj; Task { try? await Task.sleep(nanoseconds: 5_000_000_000); if self.mesaj == m { self.mesaj = nil } } }

    private func gonder(_ k: Kilit, _ g: String, sakla: Bool) async -> Bool {
        guard let u = URL(string: Depo.sunucu + k.konu + "-s") else { return false }
        var r = URLRequest(url: u, timeoutInterval: 15); r.httpMethod = "POST"; r.httpBody = Data(g.utf8); r.setValue("no", forHTTPHeaderField: "Firebase"); if !sakla { r.setValue("no", forHTTPHeaderField: "Cache") }
        do {
            let (_, y) = try await URLSession.shared.data(for: r)
            if (y as? HTTPURLResponse)?.statusCode == 429 { hata = "Bugünlük mesaj sınırı doldu, birkaç saat sonra düzelir."; return false }
            hata = nil; return true
        } catch { if !(error is CancellationError) && !Task.isCancelled { hata = "Telefonun internete ulaşamıyor." }; return false }
    }

    func yenile() async {
        guard !ornek, let pc = simdiki else { return }
        await sor(pc.kod, elle: true)
        for _ in 0..<40 { if !soruluyor || Task.isCancelled { return }; try? await Task.sleep(nanoseconds: 200_000_000) }
    }

    private func sor(_ kod: String, elle: Bool = false) async {
        if elle && Date().timeIntervalSince(sonSoru) < 4 { return }
        let k = Kilit(kod: kod); sonSoru = Date()
        guard let g = k.kapat(yon: 2, "{\"t\":\(Int64(Date().timeIntervalSince1970 * 1000))}") else { return }
        soruluyor = true; let soru = sonSoru
        guard await gonder(k, g, sakla: false) else { soruluyor = false; return }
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
        if let e = liste[i].son, e.t > d.t || e == d { return }
        liste[i].son = d; liste[i].ad = d.pc.isEmpty ? "Bilgisayar" : d.pc
        Bildirim.isle(kod, d, hepsi: herDusme)
        if let c = d.cv, bekleyen != 0, Int64(c.t) == bekleyen { bekleyen = 0; mesaj = Mesaj(metin: c.m, tur: c.ok == 1 ? 1 : 2); mesajSil() }
        if d.t >= sonSoru.timeIntervalSince1970 - 20 { soruluyor = false }
        kaydet()
    }
}
