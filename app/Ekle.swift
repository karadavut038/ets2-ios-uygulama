import SwiftUI
import AVFoundation

struct EkleEkrani: View {
    @EnvironmentObject var depo: Depo
    @Environment(\.dismiss) var kapat
    @State private var kod = ""
    @State private var hata: String?
    @State private var izinYok = false

    var body: some View {
        ZStack {
            Color.zemin.ignoresSafeArea()
            ScrollView {
                VStack(alignment: .leading, spacing: 14) {
                    HStack { Text("Kod okut").font(.system(size: 22, weight: .bold)).foregroundColor(.yazi); Spacer(); Button("Kapat") { kapat() }.foregroundColor(.bekle).frame(minHeight: 44) }
                    ZStack {
                        RoundedRectangle(cornerRadius: 18).fill(Color.kart)
                        if izinYok { Text("Kamera izni kapalı. iPhone Ayarlar'dan Roney Farm için kamerayı aç ya da kodu aşağıya yaz.").font(.system(size: 15)).foregroundColor(.soluk).multilineTextAlignment(.center).padding(24) }
                        else { Kamera(izinYok: $izinYok) { dene($0) }.clipShape(RoundedRectangle(cornerRadius: 18)) }
                    }.frame(height: 300)
                    Text("Bilgisayarda Ayarlar, Telefon uygulaması bölümündeki kareyi göster.").font(.system(size: 15)).foregroundColor(.soluk)
                    Text("Ya da kodu elle yaz").font(.system(size: 17, weight: .semibold)).foregroundColor(.yazi).padding(.top, 10)
                    TextField("20 harf ve rakam", text: $kod).font(.system(size: 18, design: .monospaced)).foregroundColor(.yazi).textInputAutocapitalization(.characters).disableAutocorrection(true).padding(.horizontal, 14).frame(height: 50).background(Color.kart).clipShape(RoundedRectangle(cornerRadius: 12))
                    if let h = hata { Text(h).font(.system(size: 14)).foregroundColor(.dustu) }
                    Button { if !dene(kod) { hata = "Kod 20 harf ve rakam olmalı, iki satırı arka arkaya yaz." } } label: { dugme("Eşleştir", ana: true) }
                }.padding(20)
            }
        }.preferredColorScheme(.dark)
    }
    @discardableResult func dene(_ s: String) -> Bool { if depo.ekle(s) { UINotificationFeedbackGenerator().notificationOccurred(.success); kapat(); return true }; return false }
}

struct Kamera: UIViewControllerRepresentable {
    @Binding var izinYok: Bool
    let bulundu: (String) -> Bool
    func makeUIViewController(context: Context) -> KameraVC { let v = KameraVC(); v.bulundu = bulundu; v.izinYok = { DispatchQueue.main.async { izinYok = true } }; return v }
    func updateUIViewController(_ v: KameraVC, context: Context) {}
}

final class KameraVC: UIViewController, AVCaptureMetadataOutputObjectsDelegate {
    var bulundu: ((String) -> Bool)?
    var izinYok: (() -> Void)?
    private let oturum = AVCaptureSession()
    private var katman: AVCaptureVideoPreviewLayer?
    private var bitti = false
    private let sira = DispatchQueue(label: "kamera")

    override func viewDidLoad() {
        super.viewDidLoad(); view.backgroundColor = .black
        AVCaptureDevice.requestAccess(for: .video) { ok in DispatchQueue.main.async { if ok { self.kur() } else { self.izinYok?() } } }
    }
    private func kur() {
        guard let c = AVCaptureDevice.default(for: .video), let g = try? AVCaptureDeviceInput(device: c), oturum.canAddInput(g) else { izinYok?(); return }
        oturum.addInput(g); let o = AVCaptureMetadataOutput(); guard oturum.canAddOutput(o) else { return }
        oturum.addOutput(o); o.setMetadataObjectsDelegate(self, queue: .main); if o.availableMetadataObjectTypes.contains(.qr) { o.metadataObjectTypes = [.qr] }
        let k = AVCaptureVideoPreviewLayer(session: oturum); k.videoGravity = .resizeAspectFill; k.frame = view.bounds; view.layer.addSublayer(k); katman = k
        sira.async { self.oturum.startRunning() }
    }
    override func viewDidLayoutSubviews() { super.viewDidLayoutSubviews(); katman?.frame = view.bounds }
    override func viewWillDisappear(_ a: Bool) { super.viewWillDisappear(a); sira.async { if self.oturum.isRunning { self.oturum.stopRunning() } } }
    func metadataOutput(_ output: AVCaptureMetadataOutput, didOutput m: [AVMetadataObject], from c: AVCaptureConnection) {
        guard !bitti, let q = m.first as? AVMetadataMachineReadableCodeObject, let s = q.stringValue else { return }
        if bulundu?(s) == true { bitti = true }
    }
}

struct AyarEkrani: View {
    @EnvironmentObject var depo: Depo
    @Environment(\.dismiss) var kapat
    let ekle: () -> Void
    @State private var silinecek: Bilgisayar?
    @State private var izin: Bool?
    var body: some View {
        ZStack {
            Color.zemin.ignoresSafeArea()
            ScrollView {
                VStack(alignment: .leading, spacing: 10) {
                    HStack { Text("Ayarlar").font(.system(size: 22, weight: .bold)).foregroundColor(.yazi); Spacer(); Button("Kapat") { kapat() }.foregroundColor(.bekle).frame(minHeight: 44) }
                    baslik("Bilgisayarlar")
                    if depo.liste.isEmpty { Text("Henüz eşleştirme yok.").font(.system(size: 15)).foregroundColor(.soluk) }
                    ForEach(depo.liste) { p in
                        HStack {
                            VStack(alignment: .leading, spacing: 2) { Text(p.ad).font(.system(size: 17, weight: .semibold)).foregroundColor(.yazi); Text(p.son.map { "Son haber " + saat($0.t) } ?? "Henüz haber gelmedi").font(.system(size: 13)).foregroundColor(.soluk) }
                            Spacer(); Button { silinecek = p } label: { Text("Kaldır").font(.system(size: 15)).foregroundColor(.dustu).frame(minWidth: 60, minHeight: 44) }
                        }.padding(.horizontal, 14).padding(.vertical, 6).background(Color.kart).clipShape(RoundedRectangle(cornerRadius: 13))
                    }
                    Button { ekle() } label: { dugme("Bilgisayar ekle", ana: true) }.padding(.top, 4)
                    Text("Ev ve iş için ayrı ayrı ekleyebilirsin. Adını bilgisayardaki programdan değiştirirsin.").font(.system(size: 14)).foregroundColor(.soluk)
                    baslik("Bildirim")
                    satir("Arka planda nöbet", "Uygulama arkadayken bağlı kalır, bildirimi kendisi atar. Biraz fazla şarj yer. Uygulamayı yukarı kaydırıp kapatırsan susar.", $depo.nobet)
                    satir("Her düşmede haber ver", "Kapalıysa sadece giremeyen, sık düşen ve seni bekleyen hesaplar için bildirim gelir.", $depo.herDusme)
                    if izin == false { Button { if let u = URL(string: UIApplication.openSettingsURLString) { UIApplication.shared.open(u) } } label: { Text("iPhone'da bildirim izni kapalı, açmak için dokun").font(.system(size: 15, weight: .semibold)).foregroundColor(.dustu).frame(minHeight: 44) } }
                    Button { Bildirim.gonder("deneme", "Bildirim çalışıyor kral.", onemli: false) } label: { dugme("Deneme bildirimi", ana: false) }
                    baslik("Gizlilik")
                    Text("Bilgiler bilgisayarda şifrelenir, ntfy.sh üzerinden geçer ve sadece bu telefonda açılır. Gönderdiğin komutlar da aynı şekilde şifrelidir, sadece senin eşleştirdiğin bilgisayar kabul eder.").font(.system(size: 15)).foregroundColor(.soluk)
                    Text("Sürüm " + (Bundle.main.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String ?? "")).font(.system(size: 14)).foregroundColor(.soluk).padding(.top, 16)
                }.padding(20)
            }
        }
        .preferredColorScheme(.dark)
        .onAppear { Bildirim.izinIste { izin = $0 } }
        .alert("Kaldırılsın mı?", isPresented: Binding(get: { silinecek != nil }, set: { if !$0 { silinecek = nil } }), presenting: silinecek) { p in Button("Kaldır", role: .destructive) { depo.sil(p.kod) }; Button("Vazgeç", role: .cancel) {} } message: { p in Text(p.ad + " bu telefondan kaldırılır. Bilgisayardaki program çalışmaya devam eder.") }
    }
    func satir(_ t: String, _ a: String, _ b: Binding<Bool>) -> some View {
        Toggle(isOn: b) { VStack(alignment: .leading, spacing: 3) { Text(t).font(.system(size: 16, weight: .semibold)).foregroundColor(.yazi); Text(a).font(.system(size: 13)).foregroundColor(.soluk) } }.tint(.canli).padding(14).background(Color.kart).clipShape(RoundedRectangle(cornerRadius: 13))
    }
    func baslik(_ t: String) -> some View { Text(t).font(.system(size: 17, weight: .semibold)).foregroundColor(.yazi).padding(.top, 16) }
}
