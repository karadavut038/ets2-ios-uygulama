import Foundation
import AVFoundation
import UserNotifications
import BackgroundTasks

/// Uygulama arkadayken bağlantı kopmasın diye duyulmayan bir ses çalar. Müziği ve diğer sesleri kesmez.
final class Nobet {
    static let tek = Nobet()
    private var calar: AVAudioPlayer?
    private var istenen = false

    private init() {
        let n = NotificationCenter.default
        n.addObserver(forName: AVAudioSession.interruptionNotification, object: nil, queue: .main) { [weak self] x in
            // Telefon görüşmesi gibi bir şey araya girip bittiyse nöbete dön
            if (x.userInfo?[AVAudioSessionInterruptionTypeKey] as? UInt) == AVAudioSession.InterruptionType.ended.rawValue { self?.surdur() }
        }
        n.addObserver(forName: AVAudioSession.mediaServicesWereResetNotification, object: nil, queue: .main) { [weak self] _ in self?.calar = nil; self?.surdur() }
    }

    var calisiyor: Bool { calar?.isPlaying == true }

    func ayarla(_ acik: Bool) { istenen = acik; if acik { surdur() } else { calar?.stop(); calar = nil; try? AVAudioSession.sharedInstance().setActive(false, options: .notifyOthersOnDeactivation) } }

    func surdur() {
        guard istenen, !calisiyor else { return }
        do {
            let s = AVAudioSession.sharedInstance()
            try s.setCategory(.playback, mode: .default, options: [.mixWithOthers]); try s.setActive(true)
            if calar == nil { calar = try AVAudioPlayer(data: Nobet.sessiz()); calar?.numberOfLoops = -1; calar?.volume = 0.01 }
            calar?.play()
        } catch { calar = nil }
    }

    /// 2 saniyelik sessiz WAV
    static func sessiz() -> Data {
        let hiz: UInt32 = 8000, boy: UInt32 = hiz * 2 * 2
        var d = Data()
        func y32(_ v: UInt32) { withUnsafeBytes(of: v.littleEndian) { d.append(contentsOf: $0) } }
        func y16(_ v: UInt16) { withUnsafeBytes(of: v.littleEndian) { d.append(contentsOf: $0) } }
        d.append(contentsOf: Array("RIFF".utf8)); y32(36 + boy); d.append(contentsOf: Array("WAVEfmt ".utf8)); y32(16); y16(1); y16(1); y32(hiz); y32(hiz * 2); y16(2); y16(16)
        d.append(contentsOf: Array("data".utf8)); y32(boy); d.append(Data(count: Int(boy))); return d
    }
}

/// Yeni olayları bulup bildirim atar. Aynı olay için ikinci kere atmaz.
extension Bildirim {
    static let gorev = "com.roney.farm.yenile"
    static func izinIste(_ bitti: @escaping (Bool) -> Void) { UNUserNotificationCenter.current().requestAuthorization(options: [.alert, .sound, .badge]) { ok, _ in DispatchQueue.main.async { bitti(ok) } } }

    static func isle(_ kod: String, _ d: Durum, hepsi: Bool) {
        let u = UserDefaults.standard, a = "gorulen-" + kod, b = "ilk-" + kod
        var ilk = u.double(forKey: b); if ilk == 0 { ilk = d.t - 60; u.set(ilk, forKey: b) }
        let eski = u.stringArray(forKey: a) ?? [], y = yeniler(d.e, gorulen: Set(eski), ilk: max(ilk, d.t - 3 * 3600), hepsi: hepsi)
        u.set(Array((eski + d.e.map(kimlik).filter { !eski.contains($0) }).suffix(120)), forKey: a)
        if y.count > 3 { gonder(d.pc, "\(y.count) yeni olay. Son: " + (y.last?.metin ?? ""), onemli: y.contains { $0.tur == "a" }) } else { for o in y { gonder(d.pc, o.metin, onemli: o.tur == "a") } }
    }
    static func gonder(_ baslik: String, _ metin: String, onemli: Bool) {
        let c = UNMutableNotificationContent(); c.title = baslik.isEmpty ? "Roney Farm" : "Roney Farm, " + baslik; c.body = metin; c.sound = .default; c.threadIdentifier = baslik
        if #available(iOS 15.0, *), onemli { c.interruptionLevel = .active }
        UNUserNotificationCenter.current().add(UNNotificationRequest(identifier: UUID().uuidString, content: c, trigger: nil))
    }
    static func uyandirmaKur() { let r = BGAppRefreshTaskRequest(identifier: gorev); r.earliestBeginDate = Date(timeIntervalSinceNow: 15 * 60); try? BGTaskScheduler.shared.submit(r) }
}
