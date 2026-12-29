import SwiftUI

extension Color {
    init(_ h: UInt32) { self.init(red: Double(h >> 16 & 255) / 255, green: Double(h >> 8 & 255) / 255, blue: Double(h & 255) / 255) }
    static let zemin = Color(0x10191E), kart = Color(0x18242B), kart2 = Color(0x20303A), cizgi = Color(0x2A3C47), yazi = Color(0xE8EFF1), soluk = Color(0x93A8B2)
    static let canli = Color(0x45BE92), bekle = Color(0xF0AE42), dustu = Color(0xE8685A), iz = Color(0x263640)
}

func sure(_ s: Double) -> String {
    let t = max(0, Int(s)); if t < 60 { return "\(t) sn" }
    let m = t / 60; if m < 60 { return "\(m) dk" }
    return "\(m / 60) sa" + (m % 60 > 0 ? " \(m % 60) dk" : "")
}
func saat(_ t: Double) -> String {
    let f = DateFormatter(); f.locale = Locale(identifier: "tr_TR"); let d = Date(timeIntervalSince1970: t)
    f.dateFormat = Calendar.current.isDateInToday(d) ? "HH:mm" : "d MMM HH:mm"; return f.string(from: d)
}

/// Roney imzası, bilgisayardaki programla aynı çizim.
struct Imza: View {
    var h: CGFloat = 32
    var body: some View {
        Canvas { g, _ in
            let u = h / 10
            func p(_ o: CGFloat, _ x: CGFloat, _ y: CGFloat) -> CGPoint { CGPoint(x: (o + x) * u - 0.2 * y * u + h * 0.2, y: y * u) }
            var a = Path(); var o: CGFloat = 1
            a.addLines([p(o, 0, 10), p(o, 0, 1), p(o, 5.6, 1), p(o, 5.6, 5.6), p(o, 1.8, 5.6)]); a.move(to: p(o, 3, 5.6)); a.addLine(to: p(o, 6.4, 10)); o += 9.4
            a.addLines([p(o, 0, 1), p(o, 5.8, 1), p(o, 5.8, 9), p(o, 0, 9)]); a.closeSubpath(); o += 9.4
            a.addLines([p(o, 0, 10), p(o, 0, 1.6), p(o, 5.8, 8.4), p(o, 5.8, 0)]); o += 9.4
            a.addLines([p(o, 6.2, 1), p(o, 0, 1), p(o, 0, 9), p(o, 6.2, 9)]); a.move(to: p(o, 1, 5)); a.addLine(to: p(o, 5.2, 5)); o += 9.4
            a.addLines([p(o, -0.6, 0), p(o, 3, 5.4), p(o, 6.6, 0)]); a.move(to: p(o, 3, 4.6)); a.addLine(to: p(o, 3, 10))
            g.stroke(a, with: .color(.bekle), style: StrokeStyle(lineWidth: 2.1 * u, lineCap: .butt, lineJoin: .miter, miterLimit: 3))
            var k = Path(); k.move(to: p(0, -3, 8.7)); k.addLine(to: p(o, 9, 2.3)); g.stroke(k, with: .color(.zemin), lineWidth: 0.75 * u)
        }
        .frame(width: h * 4.75, height: h).accessibilityLabel("Roney")
    }
}

struct Serit: View {
    let h: Hesap
    var body: some View {
        GeometryReader { q in
            let w = q.size.width, c = stride(from: 0, to: h.p.count - 1, by: 2).map { (CGFloat(h.p[$0]) / 720, CGFloat(h.p[$0 + 1]) / 720) }
            ZStack(alignment: .leading) {
                Rectangle().fill(Color.iz)
                if let i = c.first {
                    let son: CGFloat = h.b != nil ? 1 : (c.last?.1 ?? 0)
                    Rectangle().fill(Color.dustu).frame(width: max(0, son - i.0) * w).offset(x: i.0 * w)
                    ForEach(c.indices, id: \.self) { j in Rectangle().fill(Color.canli).frame(width: max(1.5, (c[j].1 - c[j].0) * w)).offset(x: c[j].0 * w) }
                }
            }
        }
        .frame(height: 7).clipShape(Capsule()).accessibilityHidden(true)
    }
}

struct HesapKarti: View {
    @EnvironmentObject var depo: Depo
    let h: Hesap; let simdi: Double; var mudahale = false
    @State private var sor = false
    var renk: Color { h.d == 4 ? .canli : h.d == 5 ? .dustu : h.d == 0 ? (h.b != nil ? .dustu : .soluk) : .bekle }
    var body: some View {
        VStack(alignment: .leading, spacing: 7) {
            HStack(spacing: 7) {
                Text(h.i).foregroundColor(.soluk).font(.system(size: 14, weight: .medium).monospacedDigit())
                Text(h.n.isEmpty ? "İsimsiz" : h.n).font(.system(size: 16, weight: .semibold)).foregroundColor(h.n.isEmpty ? .soluk : .yazi).lineLimit(1)
                Spacer(minLength: 6)
                Circle().fill(renk).frame(width: 8, height: 8)
                Text(h.x).font(.system(size: 14, weight: .semibold)).foregroundColor(renk).lineLimit(1)
                if mudahale, let z = h.z {
                    Menu {
                        if h.d == 2 { Button { depo.komut("sok", z) } label: { Label("Şimdi oyuna sok", systemImage: "play.fill") } }
                        if h.d == 0 && h.o == 1 { Button { depo.komut("ac", z) } label: { Label("Client'ı aç", systemImage: "power") } }
                        if h.d != 0 { Button(role: .destructive) { sor = true } label: { Label("Client'ı kapat, yeniden girsin", systemImage: "arrow.triangle.2.circlepath") } }
                    } label: { Image(systemName: "ellipsis.circle").font(.system(size: 20)).foregroundColor(.soluk).frame(width: 40, height: 34, alignment: .trailing).contentShape(Rectangle()) }.accessibilityLabel(h.i + " için işlemler")
                }
            }
            HStack(alignment: .firstTextBaseline, spacing: 7) {
                if let b = h.b {
                    Text(sure(simdi - b)).font(.system(size: 24, weight: .semibold).monospacedDigit()).foregroundColor(h.oyunda ? .yazi : renk).lineLimit(1).fixedSize()
                    Text(h.oyunda ? "bu oturum" : "dışarıda").font(.system(size: 13)).foregroundColor(.soluk).lineLimit(1)
                } else { Text("-").font(.system(size: 24, weight: .semibold)).foregroundColor(.soluk) }
                Spacer(minLength: 6)
                if let c = h.h, c > 0, h.oyunda { Text("CH\(c)").font(.system(size: 14, weight: .semibold)).foregroundColor(.soluk).lineLimit(1) }
            }
            HStack {
                Text("Bugün " + sure(h.u)).lineLimit(1)
                Spacer(minLength: 6)
                Text(h.f > 0 ? "\(h.f) düşme" : "Düşme yok").lineLimit(1)
            }.font(.system(size: 14).monospacedDigit()).foregroundColor(.soluk)
            Serit(h: h)
        }
        .padding(.horizontal, 14).padding(.vertical, 12).background(Color.kart).clipShape(RoundedRectangle(cornerRadius: 14))
        .alert(h.i + (h.n.isEmpty ? "" : " " + h.n) + " kapatılsın mı?", isPresented: $sor) { Button("Kapat", role: .destructive) { depo.komut("yeniden", h.z ?? -1) }; Button("Vazgeç", role: .cancel) {} } message: { Text("Client kapanır. Yeniden açılınca nöbetçi oyuna sokar.") }
    }
}

struct AnaEkran: View {
    @EnvironmentObject var depo: Depo
    @State private var ekle = false
    @State private var ayar = false
    @State private var kapatSor = false

    var body: some View {
        ZStack {
            Color.zemin.ignoresSafeArea()
            VStack(spacing: 0) {
                HStack {
                    Imza()
                    Spacer()
                    if depo.durum != nil && !depo.ornek { Button { Task { await depo.yenile() } } label: { Group { if depo.soruluyor { ProgressView().tint(.bekle) } else { Image(systemName: "arrow.clockwise") } }.frame(width: 44, height: 44) }.accessibilityLabel("Yenile") }
                    Button { ayar = true } label: { Image(systemName: "gearshape").frame(width: 44, height: 44) }.accessibilityLabel("Ayarlar")
                }
                .font(.system(size: 19, weight: .medium)).foregroundColor(.soluk).padding(.leading, 16).padding(.trailing, 6).padding(.top, 6)
                if let d = depo.durum { icerik(d) } else if depo.simdiki != nil { bekleyen } else { bos }
            }
            if let m = depo.mesaj {
                VStack { Spacer()
                    HStack(spacing: 10) {
                        if m.tur == 0 { ProgressView().tint(.bekle) } else { Image(systemName: m.tur == 1 ? "checkmark.circle.fill" : "exclamationmark.triangle.fill").foregroundColor(m.tur == 1 ? .canli : .bekle) }
                        Text(m.metin).font(.system(size: 15, weight: .semibold)).foregroundColor(.yazi); Spacer(minLength: 0)
                    }.padding(16).background(Color.cizgi).clipShape(RoundedRectangle(cornerRadius: 14)).padding(16)
                }.transition(.move(edge: .bottom).combined(with: .opacity)).accessibilityAddTraits(.updatesFrequently)
            }
        }
        .animation(.easeOut(duration: 0.2), value: depo.mesaj)
        .preferredColorScheme(.dark)
        .sheet(isPresented: $ekle) { EkleEkrani().environmentObject(depo) }
        .sheet(isPresented: $ayar) { AyarEkrani(ekle: { ayar = false; DispatchQueue.main.asyncAfter(deadline: .now() + 0.5) { ekle = true } }).environmentObject(depo) }
    }

    func icerik(_ d: Durum) -> some View {
        TimelineView(.periodic(from: .now, by: 1)) { z in
            let gercek = z.date.timeIntervalSince1970, yas = depo.ornek ? 0 : max(0, gercek - d.t), simdi = min(gercek, d.t + 150) // haber kesildiyse süreyi saydırma
            ScrollView {
                VStack(alignment: .leading, spacing: 0) {
                    if depo.liste.count > 1 && !depo.ornek { secici.padding(.bottom, 12) }
                    ozet(d, yas)
                    ForEach(gruplar(d), id: \.0) { g in
                        Text(g.0).font(.system(size: 17, weight: .semibold)).foregroundColor(.yazi).padding(.top, 20).padding(.bottom, 8).padding(.leading, 2)
                        VStack(spacing: 8) { ForEach(g.1, id: \.i) { HesapKarti(h: $0, simdi: simdi, mudahale: d.m == 1) } }
                    }
                    if d.s.isEmpty { Text("Bu bilgisayarda henüz client görülmedi.").font(.system(size: 15)).foregroundColor(.soluk).padding(.top, 24) }
                    if !d.e.isEmpty {
                        Text("Son olaylar").font(.system(size: 17, weight: .semibold)).foregroundColor(.yazi).padding(.top, 24).padding(.bottom, 4).padding(.leading, 2)
                        ForEach(d.e, id: \.self) { o in
                            HStack(alignment: .firstTextBaseline, spacing: 10) {
                                Circle().fill(o.tur == "k" || o.tur == "a" ? Color.dustu : o.tur == "s" || o.tur == "o" ? .bekle : .canli).frame(width: 7, height: 7)
                                Text(saat(o.t)).font(.system(size: 14, weight: .medium).monospacedDigit()).foregroundColor(.soluk)
                                Text(o.metin).font(.system(size: 14)).foregroundColor(.yazi); Spacer(minLength: 0)
                            }.padding(.vertical, 7)
                        }
                    }
                    if depo.ornek { Button { depo.ornek = false } label: { dugme("Örnekten çık", ana: false) }.padding(.top, 20) }
                }
                .padding(.horizontal, 16).padding(.top, 8).padding(.bottom, 32)
            }
            .refreshable { await depo.yenile() }
        }
    }

    func gruplar(_ d: Durum) -> [(String, [Hesap])] {
        var r: [(String, [Hesap])] = []
        for h in d.s { let no = h.i.split(separator: "-").first.map(String.init) ?? ""; let ad = h.k + "  ·  Client " + no; if let i = r.firstIndex(where: { $0.0 == ad }) { r[i].1.append(h) } else { r.append((ad, [h])) } }
        return r
    }

    var secici: some View {
        ScrollView(.horizontal, showsIndicators: false) {
            HStack(spacing: 8) { ForEach(depo.liste) { p in
                Button { depo.sec(p.kod) } label: { Text(p.ad).font(.system(size: 15, weight: .semibold)).foregroundColor(p.kod == depo.secili ? .zemin : .yazi).padding(.horizontal, 16).frame(height: 38).background(p.kod == depo.secili ? Color.bekle : Color.kart2).clipShape(Capsule()) }
            } }
        }
    }

    func ozet(_ d: Durum, _ yas: Double) -> some View {
        let n = d.s.filter { $0.oyunda }.count, eski = yas > 150
        return VStack(alignment: .leading, spacing: 12) {
            HStack(alignment: .firstTextBaseline, spacing: 8) {
                Text("\(n)/\(d.s.count)").font(.system(size: 44, weight: .bold).monospacedDigit()).foregroundColor(eski ? .soluk : n == d.s.count ? .canli : .bekle)
                Text("oyunda").font(.system(size: 17)).foregroundColor(.soluk)
                Spacer()
                Text(depo.ornek ? "Örnek" : d.pc).font(.system(size: 15, weight: .semibold)).foregroundColor(.soluk).lineLimit(1)
            }
            HStack(alignment: .top, spacing: 10) {
                VStack(alignment: .leading, spacing: 3) {
                    Text(d.g == 1 ? "Nöbetçi açık" : "Nöbetçi kapalı").font(.system(size: 16, weight: .semibold)).foregroundColor(d.g == 1 ? .yazi : .bekle)
                    Text(d.l).font(.system(size: 14)).foregroundColor(.soluk).fixedSize(horizontal: false, vertical: true)
                }
                Spacer(minLength: 0)
                if d.m == 1 { Toggle("Nöbetçi", isOn: Binding(get: { d.g == 1 }, set: { depo.komut("nobetci", $0 ? 1 : 0) })).labelsHidden().tint(.canli) }
            }
            HStack(spacing: 0) {
                sayi(sure(d.s.reduce(0) { $0 + $1.u }), "bugün toplam"); Spacer(); sayi("\(d.s.reduce(0) { $0 + $1.f })", "düşme"); Spacer(); sayi("%\(d.r)", "RAM"); Spacer(); sayi("%\(d.c)", "işlemci")
            }
            if d.m == 1 {
                HStack(spacing: 10) {
                    let bek = d.s.filter { $0.d == 2 }.count
                    kucuk(bek > 0 ? "Bekleyen \(bek) hesabı sok" : "Bekleyen yok", bek > 0) { depo.komut("hepsi") }
                    kucuk("RAM boşalt", false) { depo.komut("ram") }
                }
                let acik = d.s.filter { $0.d != 0 }.count
                if acik > 0 {
                    Button { kapatSor = true } label: { Text("Tüm client'ları kapat").font(.system(size: 15, weight: .semibold)).foregroundColor(.dustu).frame(maxWidth: .infinity).frame(height: 44).background(Color(0x33272A)).clipShape(RoundedRectangle(cornerRadius: 11)) }.buttonStyle(.plain)
                        .alert("\(acik) client'ın hepsi kapatılsın mı?", isPresented: $kapatSor) { Button("Hepsini kapat", role: .destructive) { depo.komut("kapat") }; Button("Vazgeç", role: .cancel) {} } message: { Text(d.g == 1 ? "Yeniden açıldıklarında nöbetçi oyuna sokar. Açılıp girmesinler istiyorsan önce nöbetçiyi kapat." : "Nöbetçi kapalı, yeniden açılsalar da oyuna sokulmazlar.") }
                }
            }
            if let h = depo.hata { uyari(h) } else if eski && !depo.soruluyor { uyari("Bilgisayardan haber yok. Gördüğün durum " + sure(yas) + " öncesinin. Bilgisayar ya da program kapalı olabilir.") }
            else if !depo.ornek { Text(depo.soruluyor ? "Bilgisayara soruluyor" : "Güncel, " + saat(d.t)).font(.system(size: 13)).foregroundColor(.soluk) }
        }
        .padding(16).background(Color.kart).clipShape(RoundedRectangle(cornerRadius: 18))
    }
    func kucuk(_ t: String, _ ana: Bool, _ is_: @escaping () -> Void) -> some View { Button(action: is_) { Text(t).font(.system(size: 15, weight: .semibold)).foregroundColor(ana ? Color(0x1B1405) : .yazi).lineLimit(1).minimumScaleFactor(0.8).frame(maxWidth: .infinity).frame(height: 44).background(ana ? Color.bekle : Color.kart2).clipShape(RoundedRectangle(cornerRadius: 11)) }.buttonStyle(.plain) }
    func sayi(_ a: String, _ b: String) -> some View { VStack(alignment: .leading, spacing: 1) { Text(a).font(.system(size: 18, weight: .semibold).monospacedDigit()).foregroundColor(.yazi); Text(b).font(.system(size: 12)).foregroundColor(.soluk) } }
    func uyari(_ t: String) -> some View { Text(t).font(.system(size: 14)).foregroundColor(.yazi).padding(10).frame(maxWidth: .infinity, alignment: .leading).background(Color(0x5A2F2E)).clipShape(RoundedRectangle(cornerRadius: 10)) }

    var bekleyen: some View {
        VStack(spacing: 14) {
            if depo.liste.count > 1 { secici.padding(.horizontal, 16) }
            Spacer(); if depo.soruluyor { ProgressView().tint(.bekle).scaleEffect(1.3) }
            Text(depo.soruluyor ? "Bilgisayara soruluyor" : "Bilgisayardan cevap gelmedi").font(.system(size: 19, weight: .semibold)).foregroundColor(.yazi)
            Text(depo.hata ?? "Bilgisayarda Roney Farm Nöbetçisi açık olmalı. Ayarlar'da Telefon uygulaması da açık olsun.").font(.system(size: 15)).foregroundColor(.soluk).multilineTextAlignment(.center)
            Button { Task { await depo.yenile() } } label: { dugme("Yeniden sor", ana: true) }.padding(.top, 6); Spacer(); Spacer()
        }.padding(.horizontal, 28)
    }
    var bos: some View {
        VStack(spacing: 12) {
            Spacer()
            Text("Bilgisayarını eşleştir").font(.system(size: 24, weight: .bold)).foregroundColor(.yazi)
            Text("Bilgisayardaki programda Ayarlar'ı aç, Telefon uygulaması'nı aç konumuna getir. Çıkan kodu buradan okut.").font(.system(size: 16)).foregroundColor(.soluk).multilineTextAlignment(.center).padding(.bottom, 10)
            Button { ekle = true } label: { dugme("Kod okut", ana: true) }
            Button { depo.ornek = true } label: { dugme("Örneğe bak", ana: false) }
            Spacer(); Spacer()
        }.padding(.horizontal, 28)
    }
}

func dugme(_ t: String, ana: Bool) -> some View { Text(t).font(.system(size: 17, weight: .semibold)).foregroundColor(ana ? Color(0x1B1405) : .yazi).frame(maxWidth: .infinity).frame(height: 50).background(ana ? Color.bekle : Color.kart2).clipShape(RoundedRectangle(cornerRadius: 13)) }
