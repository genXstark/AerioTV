import XCTest
import UIKit

/// tvOS 27 beta crash-repro harness. LOCAL ONLY, not committed (matches the
/// AerioUITests iOS precedent). Cold-launches the app and hammers the Siri
/// remote Select button (plus focus moves and occasional Menu) through the
/// cold-start window (channels -> EPG -> VOD phases, ~65s) to try to reproduce
/// the tvOS 27.0 beta AttributeGraph "accessing attribute in a different
/// namespace" SIGABRT that fired when Select events flooded the guide while
/// stores were publishing.
///
/// Pass criterion: the app is still runningForeground after the storm window,
/// two cold starts in a row.
final class AerioTVUITests: XCTestCase {

    /// Run-loop-friendly wait. The C sleep() blocks the runner's main
    /// thread; on the SIMULATOR the FrontBoard scene-update watchdog kills
    /// the runner for that (0x8BADF00D after 10s). Spinning the run loop
    /// keeps scene updates serviced on both simulator and device.
    private func pause(_ seconds: TimeInterval) {
        RunLoop.current.run(until: Date().addingTimeInterval(seconds))
    }

    override func setUpWithError() throws {
        continueAfterFailure = false
    }

    /// Issue #36 discovery: dump the tvOS Settings app's accessibility tree so
    /// the Atmos toggle navigation can be written from facts (menu labels on
    /// tvOS 27 beta), not guesses. Read the dump from the xcodebuild output.
    func testDumpSettingsTree() throws {
        let settings = XCUIApplication(bundleIdentifier: "com.apple.TVSettings")
        settings.launch()
        pause(4)
        // NSLog from the on-device runner is not captured by xcodebuild stdout,
        // so persist the tree into the runner's own container and pull it with:
        // devicectl device copy from --domain-type appDataContainer
        //   --domain-identifier app.molinete.aerio.AerioTVUITests.xctrunner
        //   --source tmp/settings_tree.txt
        let tree = settings.debugDescription
        let url = FileManager.default.temporaryDirectory.appendingPathComponent("settings_tree.txt")
        try tree.write(to: url, atomically: true, encoding: .utf8)
        NSLog("AERIO-UITEST: tree (%d chars) written to %@", tree.count, url.path)
        settings.terminate()
    }

    /// Move focus down (then up) until the given cell has focus; then Select.
    @discardableResult
    private func focusAndSelect(_ app: XCUIApplication, labelContains needle: String) -> Bool {
        let remote = XCUIRemote.shared
        let target = app.cells.matching(NSPredicate(format: "label CONTAINS[c] %@", needle)).firstMatch
        guard target.waitForExistence(timeout: 5) else {
            NSLog("AERIO-UITEST: no cell containing '%@'", needle)
            return false
        }
        for pass in 0..<2 {
            for _ in 0..<25 {
                if target.hasFocus { break }
                remote.press(pass == 0 ? .down : .up)
                pause(0.3)
            }
            if target.hasFocus { break }
        }
        guard target.hasFocus else {
            NSLog("AERIO-UITEST: could not focus '%@'", needle)
            return false
        }
        remote.press(.select)
        pause(2)
        return true
    }

    private func dump(_ app: XCUIApplication, to name: String) throws {
        let url = FileManager.default.temporaryDirectory.appendingPathComponent(name)
        try app.debugDescription.write(to: url, atomically: true, encoding: .utf8)
        NSLog("AERIO-UITEST: dumped %@", name)
    }

    /// Issue #36 discovery hop 2: enter Video and Audio, dump it; if an Audio
    /// Format / Dolby row exists, enter and dump that too.
    func testDumpVideoAudioPages() throws {
        let settings = XCUIApplication(bundleIdentifier: "com.apple.TVSettings")
        settings.launch()
        pause(3)
        XCTAssertTrue(focusAndSelect(settings, labelContains: "Video and Audio"))
        try dump(settings, to: "va_page.txt")
        if focusAndSelect(settings, labelContains: "Audio Format") {
            try dump(settings, to: "af_page.txt")
        } else if focusAndSelect(settings, labelContains: "Dolby") {
            try dump(settings, to: "af_page.txt")
        }
        settings.terminate()
    }

    /// Parity-suite device verification: with the TMDB key already in the
    /// device keychain (applied via the -tmdbAPIKeyOverride launch-arg run)
    /// and the toggle passed per-launch, open a movie detail and assert the
    /// TMDB surfaces actually rendered: Cast & Crew strip, person bio sheet
    /// with pinned Close, Known For strip, and the deep-link result (either
    /// a pushed detail or the "Not in your library." miss).
    func testTMDBSuiteOnDevice() throws {
        let app = XCUIApplication()
        let remote = XCUIRemote.shared
        var args = ["-programPostersTMDBEnabled", "YES",
                    "-debugLoggingEnabled", "YES"]
        // The TMDB key arrives via the runner environment
        // (TEST_RUNNER_TMDB_KEY_OVERRIDE on the xcodebuild command line)
        // so it never lives in this file.
        if let key = ProcessInfo.processInfo.environment["TMDB_KEY_OVERRIDE"], !key.isEmpty {
            args += ["-tmdbAPIKeyOverride", key]
        }
        app.launchArguments = args
        app.launch()
        pause(30)  // initial sync

        // Navigate to the On Demand tab by ELEMENT, not by blind step
        // counts (the tab bar is Live TV / Favorites / DVR / On Demand /
        // Settings, and Up from the guide lands in the filter-pill row
        // first; both broke the blind walk in earlier runs).
        NSLog("AERIO-UITEST: focusing the On Demand tab")
        let onDemandTab = app.buttons["On Demand"]
        XCTAssertTrue(onDemandTab.waitForExistence(timeout: 10), "On Demand tab not found")
        for _ in 0..<5 { remote.press(.up); pause(0.35) }
        var hops = 0
        while !onDemandTab.hasFocus && hops < 12 {
            remote.press(.right)
            pause(0.4)
            hops += 1
        }
        // One more Up pass in case the first Ups were consumed by pills.
        if !onDemandTab.hasFocus {
            for _ in 0..<3 { remote.press(.up); pause(0.35) }
            hops = 0
            while !onDemandTab.hasFocus && hops < 12 {
                remote.press(.right)
                pause(0.4)
                hops += 1
            }
        }
        XCTAssertTrue(onDemandTab.hasFocus, "could not focus the On Demand tab")
        remote.press(.select)
        // The grid populates from a 5000-item library; selecting during
        // the load hits nothing (the first run failed exactly here).
        NSLog("AERIO-UITEST: waiting for the grid to populate")
        pause(30)

        // Walk down into the grid and keep trying until a DETAIL screen
        // is actually open (hero badge, Genre row, or the strip itself).
        var detailOpen = false
        for attempt in 0..<6 {
            remote.press(.down)
            pause(0.5)
            remote.press(.select)
            pause(7)
            if app.staticTexts["MOVIE"].exists
                || app.staticTexts["Genre"].exists
                || app.staticTexts["Cast & Crew"].exists {
                detailOpen = true
                NSLog("AERIO-UITEST: detail open after attempt \(attempt)")
                break
            }
            NSLog("AERIO-UITEST: attempt \(attempt) did not open a detail; backing out")
            remote.press(.menu)
            pause(2)
        }
        XCTAssertTrue(detailOpen, "never reached a VOD detail screen")

        let castHeader = app.staticTexts["Cast & Crew"]
        XCTAssertTrue(castHeader.waitForExistence(timeout: 20),
                      "Cast & Crew strip did not render on the open detail")
        NSLog("AERIO-UITEST: Cast & Crew strip rendered")

        // Walk focus down to the strip and open the first person card.
        var opened = false
        for _ in 0..<10 {
            remote.press(.down)
            pause(0.45)
            remote.press(.select)
            pause(4)
            if app.staticTexts["Known For"].exists || app.buttons["Close"].exists {
                opened = true
                break
            }
        }
        NSLog("AERIO-UITEST: bio sheet opened = \(opened)")
        XCTAssertTrue(opened, "could not open a person bio sheet from the strip")
        pause(4)  // bio + knownFor fetch

        let knownFor = app.staticTexts["Known For"]
        NSLog("AERIO-UITEST: Known For exists = \(knownFor.exists)")

        if knownFor.exists {
            // Focus into the strip and press a tile: either a new detail
            // pushes (sheet gone) or the miss message shows.
            for _ in 0..<4 { remote.press(.down); pause(0.4) }
            remote.press(.select)
            pause(8)
            let miss = app.staticTexts["Not in your library."].exists
            let sheetStillUp = app.buttons["Close"].exists
            NSLog("AERIO-UITEST: knownFor tap -> miss=\(miss) sheetStillUp=\(sheetStillUp)")
            // Either outcome is a pass; both prove the resolve pipeline ran.
            if !miss && !sheetStillUp {
                NSLog("AERIO-UITEST: deep-link pushed a new detail; pressing Menu to return")
                remote.press(.menu)
                pause(3)
            }
        }
        XCTAssertEqual(app.state, .runningForeground)
        app.terminate()
    }

    /// Parity P3 item 12 probe: does the tvOS YouTube app accept a deep
    /// link now that it is installed? The app-side -debugYouTubeProbe hook
    /// fires canOpenURL + open() at +8s (youtube://) and +14s (universal
    /// https). If either open succeeds, OUR app leaves the foreground.
    /// Read [YT-PROBE] lines from the pulled debug log for the details.
    func testYouTubeProbe() throws {
        let app = XCUIApplication()
        app.launchArguments = ["-debugYouTubeProbe", "dQw4w9WgXcQ",
                               "-debugLoggingEnabled", "YES"]
        app.launch()
        pause(22)
        let state = app.state
        NSLog("AERIO-UITEST: post-probe app state = \(state.rawValue) (4 = still foreground; lower = something opened over us)")
        app.terminate()
    }

    /// Issue #36 no-regression check: play a channel with file logging on,
    /// long enough for the post-restart [AUDIO-HEALTH] check (+2.5s) to fire.
    /// Afterward pull Library/Caches/aerio_debug_logs.txt from the app
    /// container and verify audio negotiated (dec_ch > 0) and no
    /// [AUDIO-FALLBACK] fired on this non-Atmos setup.
    func testPlaybackAudioHealth() throws {
        let app = XCUIApplication()
        app.launchArguments = ["-debugLoggingEnabled", "YES",
                               // Remux evaluation: route raw TS channels
                               // through the on-device TS-to-HLS remuxer.
                               "-playback.avplayerRemuxTS", "YES",
                               // Also exercise the capability probe (the
                               // sim's server has no native HLS, so this
                               // validates the negative path + fallback).
                               "-playback.avplayerHLS", "YES"]
        app.launch()
        pause(30)
        // A single Select can land on non-playable chrome; walk down into the
        // guide rows and press Select repeatedly so at least one press starts
        // playback (channel flips along the way are fine).
        let remote = XCUIRemote.shared
        for _ in 0..<5 {
            remote.press(.down)
            pause(0.4)
            remote.press(.select)
            pause(5)
        }
        pause(15)
        XCTAssertEqual(app.state, .runningForeground)
        app.terminate()
    }

    func testSiriRemoteOpensBothPlaylistForms() throws {
        let app = XCUIApplication()
        let remote = XCUIRemote.shared
        app.launch()

        func button(_ title: String) -> XCUIElement {
            app.buttons.matching(NSPredicate(format: "label CONTAINS[c] %@", title)).firstMatch
        }

        func choose(_ target: XCUIElement) throws {
            XCTAssertTrue(target.waitForExistence(timeout: 12), app.debugDescription)
            for direction: XCUIRemote.Button in [.down, .up] {
                for _ in 0..<12 {
                    if target.hasFocus {
                        remote.press(.select)
                        return
                    }
                    remote.press(direction)
                    pause(0.16)
                }
            }
            throw NSError(domain: "RemoteFocus", code: 1,
                          userInfo: [NSLocalizedDescriptionKey: "Could not focus " + target.label])
        }

        try choose(button("Connect a Server"))
        for type in ["M3U Playlist", "Xtream Codes"] {
            if !button(type).exists {
                try choose(button("Other source types"))
            }
            try choose(button(type))
            let field = app.textFields.firstMatch
            XCTAssertTrue(field.waitForExistence(timeout: 12), app.debugDescription)
            remote.press(.menu)
            XCTAssertTrue(button("Other source types").waitForExistence(timeout: 3) || button(type).exists,
                          app.debugDescription)
        }
        remote.press(.menu)
        XCTAssertTrue(button("Connect a Server").waitForExistence(timeout: 12), app.debugDescription)
        XCTAssertEqual(app.state, .runningForeground)
    }

    func testSiriRemotePausesAndResumesRenderedVideo() throws {
        let app = XCUIApplication()
        app.launchArguments = ["-AerioFadeProbeURL", "http://127.0.0.1:18796/signal.m3u8"]
        app.launch()
        defer { app.terminate() }

        // The fixture varies the brightness of the whole picture. Sample away from
        // the transport buttons so the remote interface alone cannot look like playback.
        func brightness() throws -> Int {
            let screen = try XCTUnwrap(XCUIScreen.main.screenshot().image.cgImage)
            let width = CGFloat(screen.width), height = CGFloat(screen.height)
            let rect = CGRect(x: width * 0.33, y: height * 0.36,
                              width: width * 0.34, height: height * 0.14).integral
            let crop = try XCTUnwrap(screen.cropping(to: rect))
            var grey = [UInt8](repeating: 0, count: 16)
            try grey.withUnsafeMutableBytes { bytes in
                let context = try XCTUnwrap(CGContext(data: bytes.baseAddress, width: 4, height: 4,
                    bitsPerComponent: 8, bytesPerRow: 4, space: CGColorSpaceCreateDeviceGray(),
                    bitmapInfo: CGImageAlphaInfo.none.rawValue))
                context.draw(crop, in: CGRect(x: 0, y: 0, width: 4, height: 4))
            }
            return grey.map(Int.init).reduce(0, +) / grey.count
        }

        func variation() throws -> Int {
            var values: [Int] = []
            for _ in 0..<7 {
                values.append(try brightness())
                pause(0.26)
            }
            return (values.max() ?? 0) - (values.min() ?? 0)
        }

        var startVariation = 0
        let deadline = Date().addingTimeInterval(25)
        repeat { startVariation = try variation() }
        while startVariation < 40 && Date() < deadline
        XCTAssertGreaterThanOrEqual(startVariation, 40, "The generated video must be visibly playing.")

        XCUIRemote.shared.press(.playPause)
        pause(3)
        let pausedVariation = try variation()
        XCTAssertLessThanOrEqual(pausedVariation, 10, "The picture must stay still after Pause.")

        XCUIRemote.shared.press(.playPause)
        pause(1)
        let resumedVariation = try variation()
        XCTAssertGreaterThanOrEqual(resumedVariation, 40, "The picture must move again after Play.")
        XCTAssertEqual(app.state, .runningForeground)
        print("Siri Remote picture variation before/pause/resume", startVariation, pausedVariation, resumedVariation)
    }

    func testColdStartSelectMash() throws {
        let app = XCUIApplication()
        let remote = XCUIRemote.shared

        for round in 1...2 {
            app.terminate()
            pause(2)
            app.launch()
            NSLog("AERIO-UITEST: round \(round) launched; mashing through the cold-start window")

            let start = Date()
            var presses = 0
            while Date().timeIntervalSince(start) < 80 {
                remote.press(.select)
                pause(0.35)
                presses += 1
                if presses % 5 == 0 { remote.press(.down); pause(0.15) }
                if presses % 9 == 0 { remote.press(.up); pause(0.15) }
                // Menu exercises the back-flow (chrome/guide/scroll-to-top). If a
                // press ever reaches the system and backgrounds the app, pull it
                // back to the foreground instead of mashing the home screen.
                if presses % 13 == 0 {
                    remote.press(.menu)
                    pause(0.25)
                    if app.state != .runningForeground {
                        NSLog("AERIO-UITEST: app left foreground after menu; reactivating")
                        app.activate()
                        pause(2)
                    }
                }
                if presses % 20 == 0 {
                    if app.state != .runningForeground {
                        XCTFail("app died mid-mash (round \(round), press \(presses), elapsed \(Int(Date().timeIntervalSince(start)))s)")
                        return
                    }
                }
            }
            XCTAssertEqual(app.state, .runningForeground,
                           "app not running at end of round \(round) after \(presses) presses")
            NSLog("AERIO-UITEST: round \(round) complete; app alive after \(presses) presses")
        }
    }

    /// Evidence probe: start remuxed playback in the native AVPlayer
    /// screen, surface the transport, and dump the accessibility tree so
    /// we can see EXACTLY which transportBarCustomMenuItems AVKit
    /// rendered (the device report says only "Options" shows).
    func testNativeTransportDump() throws {
        let app = XCUIApplication()
        let remote = XCUIRemote.shared
        app.launchArguments = ["-debugLoggingEnabled", "YES",
                               "-playback.avplayerRemuxTS", "YES"]
        app.launch()
        pause(30)
        for _ in 0..<10 {
            remote.press(.down)
            pause(0.4)
            remote.press(.select)
            pause(3)
        }
        pause(10)   // remux spin-up + playback settle
        try dump(app, to: "native_idle.txt")
        remote.press(.down)   // surface transport / info
        pause(3)
        try dump(app, to: "native_transport.txt")
        remote.press(.down)
        pause(3)
        try dump(app, to: "native_transport2.txt")
        app.terminate()
    }

}
