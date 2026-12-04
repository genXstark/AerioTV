import SwiftUI

@main struct InstallHost: App {
    var body: some Scene {
        WindowGroup {
#if os(iOS)
            SafariLauncher()
#else
            Text("Installation test host")
#endif
        }
    }
}

#if os(iOS)
private struct SafariLauncher: View {
    @Environment(\.openURL) private var openURL
    var body: some View {
        Button("Open Wolves TV in Safari") {
            if let url = URL(string: "http://127.0.0.1:18734/") { openURL(url) }
        }
    }
}
#endif
