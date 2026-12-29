import SwiftUI
import UserNotifications
import BackgroundTasks

final class Temsilci: NSObject, UIApplicationDelegate, UNUserNotificationCenterDelegate {
    static weak var depo: Depo?
    func application(_ a: UIApplication, didFinishLaunchingWithOptions o: [UIApplication.LaunchOptionsKey: Any]? = nil) -> Bool {
        UNUserNotificationCenter.current().delegate = self
        BGTaskScheduler.shared.register(forTaskWithIdentifier: Bildirim.gorev, using: .main) { g in
            Bildirim.uyandirmaKur()
            let t = Task { @MainActor in await Temsilci.depo?.kisaBak(); g.setTaskCompleted(success: true) }
            g.expirationHandler = { t.cancel() }
        }
        return true
    }
    // Uygulama açıkken de bildirimi göster
    func userNotificationCenter(_ c: UNUserNotificationCenter, willPresent n: UNNotification, withCompletionHandler h: @escaping (UNNotificationPresentationOptions) -> Void) { h([.banner, .list, .sound]) }
}

@main
struct RoneyFarm: App {
    @UIApplicationDelegateAdaptor(Temsilci.self) private var temsilci
    @StateObject private var depo = Depo()
    @Environment(\.scenePhase) private var faz
    var body: some Scene {
        WindowGroup {
            AnaEkran().environmentObject(depo)
                .onAppear { Temsilci.depo = depo }
                .onOpenURL { if depo.ekle($0.absoluteString) { Bildirim.izinIste { _ in } } }
                .onChange(of: faz) { f in
                    if f == .active { depo.baslat(); if !depo.liste.isEmpty { Bildirim.izinIste { _ in } } }
                    else if f == .background { depo.arkaya(); Bildirim.uyandirmaKur() }
                }
        }
    }
}
