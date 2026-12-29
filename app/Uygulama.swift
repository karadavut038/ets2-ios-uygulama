import SwiftUI

@main
struct RoneyFarm: App {
    @StateObject private var depo = Depo()
    @Environment(\.scenePhase) private var faz
    var body: some Scene {
        WindowGroup {
            AnaEkran().environmentObject(depo)
                .onOpenURL { depo.ekle($0.absoluteString) }
                .onChange(of: faz) { f in if f == .active { depo.baslat() } else if f == .background { depo.durdur() } }
        }
    }
}
