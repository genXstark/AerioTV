import XCTest
#if os(iOS)
import UIKit
import Vision
#endif
final class InstallTests: XCTestCase {
    func testInstall() throws {
        continueAfterFailure = false
#if os(iOS)
        let safari = XCUIApplication(bundleIdentifier: "com.apple.mobilesafari")
        let host = XCUIApplication()
        let library = safari.buttons["Playlist"]
        host.launch()
        func screenCoordinate(_ item: XCUIElement) -> XCUICoordinate? {
            let frame = item.frame.intersection(safari.frame)
            guard !frame.isNull && !frame.isEmpty else { return nil }
            return safari.coordinate(withNormalizedOffset: .zero).withOffset(
                CGVector(dx: frame.midX - safari.frame.minX, dy: frame.midY - safari.frame.minY)
            )
        }
        func screenWords() -> [(String, CGPoint)] {
            let screen = XCUIScreen.main.screenshot().image
            guard let pixels = screen.cgImage else { return [] }
            let request = VNRecognizeTextRequest()
            request.recognitionLevel = .accurate
            request.recognitionLanguages = ["en-US"]
            request.minimumTextHeight = 0.003
            guard (try? VNImageRequestHandler(cgImage: pixels).perform([request])) != nil else { return [] }
            return (request.results ?? []).compactMap { result in
                guard let name = result.topCandidates(1).first?.string else { return nil }
                let box = result.boundingBox
                let point = CGPoint(x: box.midX, y: 1 - box.midY)
                return (name.trimmingCharacters(in: .whitespacesAndNewlines).lowercased(), point)
            }
        }
        let open = host.buttons["Open Wolves TV in Safari"]
        XCTAssertTrue(open.waitForExistence(timeout: 20), host.debugDescription)
        let phone = UIDevice.current.userInterfaceIdiom == .phone
        var phoneDashboardVisible = false
        for _ in 0..<2 {
            if !phone && safari.state == .runningForeground && library.exists && library.isHittable { break }
            host.activate()
            open.tap()
            if !safari.wait(for: .runningForeground, timeout: 12) {
                // A newly booted simulator can leave the launcher in front of the opened tab.
                safari.activate()
            }
            XCTAssertTrue(safari.wait(for: .runningForeground, timeout: 35), "Safari came to the foreground")
            let limit = Date().addingTimeInterval(60)
            if phone {
                // Safari can be in the foreground while its accessibility service is still starting.
                // Read the actual display during that interval. An early AX query can abort XCTest.
                repeat {
                    let lines = screenWords()
                    let text = lines.map { $0.0 }.joined(separator: " ")
                    if text.contains("playlist") && (text.contains("movie") || text.contains("live tv") || text.contains("channel")) {
                        phoneDashboardVisible = true
                        break
                    }
                    if let welcome = lines.first(where: { ["continue", "not now", "start browsing"].contains($0.0) }) {
                        safari.coordinate(withNormalizedOffset: CGVector(dx: welcome.1.x, dy: welcome.1.y)).tap()
                    }
                    Thread.sleep(forTimeInterval: 0.7)
                } while Date() < limit
                if phoneDashboardVisible { break }
                continue
            }
            repeat {
                if library.waitForExistence(timeout: 2) && library.isHittable { break }
                for name in ["Continue", "Not Now", "Start Browsing"] {
                    let item = safari.buttons[name].firstMatch
                    // First-use tips can dismiss themselves during XCTest's interruption handling.
                    if item.exists && item.isHittable { screenCoordinate(item)?.tap() }
                }
            } while Date() < limit
        }
        if phone {
            XCTAssertTrue(phoneDashboardVisible, "Safari must display the Wolves TV player before opening Share")
        } else {
            XCTAssertTrue(library.exists && library.isHittable, safari.debugDescription)
        }
        func action(_ name: String) -> XCUIElement {
            safari.descendants(matching: .any).matching(NSPredicate(format: "label ==[c] %@", name)).firstMatch
        }
        let share = safari.descendants(matching: .any).matching(
            NSPredicate(format: "label IN[c] %@", ["Share", "Share…", "Share...", "Share Page"] as NSArray)
        ).firstMatch
        let more = safari.buttons["More"].firstMatch
        func tapFrame(_ item: XCUIElement) {
            guard let point = screenCoordinate(item) else {
                XCTFail("Safari control has no visible frame: " + item.label)
                return
            }
            point.tap()
        }
        // A new Safari profile can display its first-use tip over More. Tapping neutral
        // page text dismisses it. Tapping the toolbar by its measured frame also
        // avoids XCTest attempting to scroll a fixed toolbar into view.
        // The UI test runner can report a 320-by-480 compatibility window.
        // Safari's full-screen accessibility frame uses the simulator's touch coordinates.
        let displaySize = safari.frame.size
        let tablet = UIDevice.current.userInterfaceIdiom == .pad || safari.frame.width > 700
        let toolbarShare = safari.buttons["ShareButton"].firstMatch
        if toolbarShare.waitForExistence(timeout: 8) &&
            !toolbarShare.frame.intersection(safari.frame).isEmpty {
            // The toolbar can expose a visible ShareButton while the
            // generic Share match reports non-hittable and there is no More menu.
            tapFrame(toolbarShare)
        } else {
            for _ in 0..<3 {
                if share.exists && share.isHittable { break }
                XCTAssertTrue(more.waitForExistence(timeout: 8), safari.debugDescription)
                let heading = safari.staticTexts["Live TV"].firstMatch
                if heading.exists && heading.isHittable { tapFrame(heading) }
                tapFrame(more)
                if share.waitForExistence(timeout: 3) && share.isHittable { break }
            }
            XCTAssertTrue(share.exists && share.isHittable, safari.debugDescription)
            tapFrame(share)
        }
        let home = action("Add to Home Screen")
        let springboard = XCUIApplication(bundleIdentifier: "com.apple.springboard")
        let systemHome = springboard.descendants(matching: .any).matching(
            NSPredicate(format: "label ==[c] 'Add to Home Screen'")
        ).firstMatch
        func visible(_ item: XCUIElement) -> Bool { item.exists && item.isHittable }
        // The Share sheet can live in a separate system process. Safari then exposes
        // its container but none of the visible actions below it to XCTest.
        func visibleWords(_ wanted: [String], above: CGFloat = 1, owner: XCUIApplication? = nil, raise: CGFloat = 0) -> XCUICoordinate? {
            guard let image = XCUIScreen.main.screenshot().image.cgImage else { return nil }
            let request = VNRecognizeTextRequest()
            request.recognitionLevel = .accurate
            request.recognitionLanguages = ["en-US"]
            request.minimumTextHeight = 0.006
            request.customWords = ["Wolves TV"]
            guard (try? VNImageRequestHandler(cgImage: image).perform([request])) != nil else { return nil }
            for observation in request.results ?? [] {
                guard let word = observation.topCandidates(1).first else { continue }
                let text = word.string.trimmingCharacters(in: .punctuationCharacters).lowercased()
                let box = observation.boundingBox
                if wanted.contains(text), 1 - box.midY < above {
                    return (owner ?? safari).coordinate(withNormalizedOffset: CGVector(dx: box.midX, dy: max(0, 1 - box.midY - raise)))
                }
            }
            return nil
        }
        // iPad presents the action list in a popover anchored to the toolbar.
        // Use that region for both OCR and scrolling instead of the iPhone sheet coordinates.
        func popoverCoordinate(_ point: CGPoint, above: CGFloat = 0) -> XCUICoordinate {
            safari.coordinate(withNormalizedOffset: CGVector(dx: point.x, dy: point.y - above))
        }
        var tabletAttempts = 0
        var choseHome = false
        let shareDeadline = Date().addingTimeInterval(115)
        while Date() < shareDeadline {
            if visible(home) || visible(systemHome) {
                (visible(home) ? home : systemHome).tap()
                choseHome = true
                break
            }
            if tablet {
                let lines = screenWords()
                if tabletAttempts % 4 == 0 { print("iPad Share popover", lines.map { $0.0 }) }
                tabletAttempts += 1
                if let row = lines.first(where: { $0.0.contains("add to home screen") || $0.0 == "home screen" }) {
                    popoverCoordinate(row.1).tap()
                    choseHome = true
                    break
                }
                // In the compact popover the icon row above contains its own More.
                // The lower action sits directly to the right of Add to Reading List.
                if let reading = lines.first(where: { $0.0.contains("reading list") }),
                   let actions = lines.first(where: { $0.0 == "more" && $0.1.x > reading.1.x && abs($0.1.y - reading.1.y) < 0.04 }) {
                    popoverCoordinate(actions.1, above: 0.03).tap()
                    Thread.sleep(forTimeInterval: 1)
                    if tabletAttempts < 8 {
                        let result = XCTAttachment(screenshot: XCUIScreen.main.screenshot())
                        result.name = "Expanded iPad sharing actions"
                        result.lifetime = .keepAlways
                        add(result)
                    }
                    continue
                }
                if let moreRow = lines.first(where: { $0.0.contains("view more") || $0.0.contains("show more") || $0.0 == "more actions" }) {
                    popoverCoordinate(moreRow.1).tap()
                    continue
                }
                let words = lines.map { $0.0 }
                let sheetLabels = ["copy", "share", "airdrop", "messages", "mail", "add bookmark", "edit actions", "add to favorites"]
                if !words.contains(where: { sheetLabels.contains($0) }),
                   words.contains("movie night"), words.contains("channel categories"),
                   !safari.popovers.firstMatch.exists, tabletAttempts % 3 == 1 {
                    // On a fresh iPad profile the first tap can merely dismiss Safari's toolbar tip.
                    tapFrame(share)
                    Thread.sleep(forTimeInterval: 1)
                    continue
                }
                let menus = [safari.popovers.firstMatch, springboard.popovers.firstMatch]
                if let popover = menus.first(where: { $0.exists && !$0.frame.isEmpty }) {
                    let start = popover.coordinate(withNormalizedOffset: CGVector(dx: 0.5, dy: 0.86))
                    let end = popover.coordinate(withNormalizedOffset: CGVector(dx: 0.5, dy: 0.36))
                    start.press(forDuration: 0.15, thenDragTo: end)
                } else {
                    let anchor = lines.first(where: { ["copy", "add bookmark", "add to favorites", "edit actions"].contains($0.0) })
                    if let anchor {
                        let item = popoverCoordinate(anchor.1)
                        item.withOffset(CGVector(dx: 0, dy: 35)).press(forDuration: 0.15, thenDragTo: item.withOffset(CGVector(dx: 0, dy: -115)))
                    }
                }
                Thread.sleep(forTimeInterval: 1)
                continue
            }
            if let target = visibleWords(["add to home screen"]) {
                target.tap()
                choseHome = true
                break
            }
            if let more = visibleWords(["view more", "show more"]) {
                more.tap()
            } else if visibleWords(["copy", "add bookmark", "add to favorites", "edit actions"]) != nil {
                let start = safari.coordinate(withNormalizedOffset: CGVector(dx: 0.53, dy: 0.86))
                let end = safari.coordinate(withNormalizedOffset: CGVector(dx: 0.53, dy: 0.35))
                start.press(forDuration: 0.1, thenDragTo: end)
            } else {
                // Allow the system service to finish rendering its initial empty container.
                Thread.sleep(forTimeInterval: 1)
            }
        }
        if !choseHome {
            let attachment = XCTAttachment(screenshot: XCUIScreen.main.screenshot())
            attachment.name = "Share sheet at timeout"
            attachment.lifetime = .keepAlways
            add(attachment)
        }
        XCTAssertTrue(choseHome, "The system Share sheet did not expose Add to Home Screen")
        let standalone = safari.switches["Open as Web App"].firstMatch
        let addButton = safari.buttons["Add"].firstMatch
        let systemAdd = springboard.buttons["Add"].firstMatch
        func confirmationFrame(_ button: XCUIElement) -> Bool {
            guard button.exists, button.isEnabled else { return false }
            let frame = button.frame.intersection(safari.frame)
            return !frame.isNull && frame.width > 1 && frame.height > 1
        }
        func confirmationVisible() -> Bool {
            if safari.state != .runningForeground { return false }
            return confirmationFrame(addButton) || confirmationFrame(systemAdd)
                || visibleWords(["add to home screen"], above: 0.55) != nil
        }
        // The system displays a disabled Add before loading the icon and name.
        // An OCR match on that button alone can dismiss Safari without installing.
        let board = springboard
        let icon = board.icons.matching(NSPredicate(format: "label CONTAINS[c] 'Wolves TV'")).firstMatch
        let resource = try XCTUnwrap(Bundle(for: InstallTests.self).url(forResource: "WolvesReference", withExtension: "png"))
        let reference = try XCTUnwrap(UIImage(contentsOfFile: resource.path)?.cgImage)
        func homeScreenIconCaption() -> CGPoint? {
            let lines = screenWords()
            let homeApps: Set<String> = ["contacts", "shortcuts", "passwords", "health", "fitness", "utilities", "files", "watch"]
            guard Set(lines.map { $0.0 }).intersection(homeApps).count >= 2 else { return nil }
            return lines.first(where: { $0.0 == "wolves tv" })?.1
        }
        func installedIconIsVisible() -> Bool {
            if homeScreenIconCaption() != nil { return true }
            if tablet && board.state == .runningForeground && icon.exists && icon.isHittable { return true }
            // Safari may retain its confirmation controls after SpringBoard displays the new icon.
            // Require a Home Screen landmark as well as this app's artwork.
            guard visibleWords(["fitness", "watch", "contacts", "files", "utilities", "app library"], owner: board) != nil,
                  let screen = XCUIScreen.main.screenshot().image.cgImage else { return false }
            return IconLocator.center(in: screen, reference: reference) != nil
        }
        let deadline = Date().addingTimeInterval(145)
        var lastTap: Date?
        var confirmed = false
        while Date() < deadline {
            if installedIconIsVisible() || (lastTap != nil && !confirmationVisible()) {
                confirmed = true
                break
            }
            if let previous = lastTap, Date().timeIntervalSince(previous) < 4 {
                Thread.sleep(forTimeInterval: 0.5)
                continue
            }
            let nameLoaded = visibleWords(["wolves tv"], above: 0.75) != nil
            if nameLoaded {
                if standalone.exists && standalone.isHittable && standalone.value as? String == "0" { standalone.tap() }
                if let confirm = [addButton, systemAdd].first(where: confirmationFrame) {
                    tapFrame(confirm)
                    lastTap = Date()
                } else if visibleWords(["add to home screen"], above: 0.55) != nil,
                          let add = visibleWords(["add"], above: 0.6) {
                    add.tap()
                    lastTap = Date()
                }
            }
            // On hosted iPhones, querying the just-created SpringBoard AX icon
            // can crash XCTest. The host taps its visible caption on the real screen.
            if lastTap != nil && ProcessInfo.processInfo.environment["WOLVES_HOST_ICON_TAP"] == "1" {
                print("Host opening installed Wolves TV icon at screen size \(Int(displaySize.width))x\(Int(displaySize.height))")
                Thread.sleep(forTimeInterval: 180)
                XCTFail("The host did not confirm the installed dashboard")
                return
            }
            Thread.sleep(forTimeInterval: 0.5)
        }
        if !confirmed {
            let attachment = XCTAttachment(screenshot: XCUIScreen.main.screenshot())
            attachment.name = "Home Screen confirmation at timeout"
            attachment.lifetime = .keepAlways
            add(attachment)
        }
        XCTAssertTrue(confirmed, "The populated Wolves TV installation sheet did not confirm and close")
        if !installedIconIsVisible() && safari.state == .runningForeground { XCUIDevice.shared.press(.home) }
        var launched = false
        // Use SpringBoard coordinates after leaving Safari. Wait for the Home
        // Screen to settle before moving to another page.
        for page in 0..<3 {
            if board.state != .runningForeground && !installedIconIsVisible() {
                XCUIDevice.shared.press(.home)
                _ = board.wait(for: .runningForeground, timeout: 8)
            }
            for _ in 0..<3 {
                if let caption = homeScreenIconCaption() {
                    print("Tapping the installed Wolves TV Home Screen icon")
                    board.coordinate(withNormalizedOffset: CGVector(dx: caption.x, dy: caption.y - 0.035)).tap()
                    launched = true
                    break
                }
                if tablet && icon.exists && icon.isHittable {
                    print("Tapping the installed Wolves TV Home Screen icon")
                    icon.tap()
                    launched = true
                    break
                }
                if let image = XCUIScreen.main.screenshot().image.cgImage,
                   let center = IconLocator.center(in: image, reference: reference) {
                    print("Tapping the installed Wolves TV Home Screen icon")
                    board.coordinate(withNormalizedOffset: center).tap()
                    launched = true
                    break
                }
                if let caption = visibleWords(["wolves tv"], owner: board, raise: 0.033) {
                    print("Tapping the installed Wolves TV Home Screen icon")
                    caption.tap()
                    launched = true
                    break
                }
                Thread.sleep(forTimeInterval: 0.5)
            }
            if launched { break }
            let direction: CGFloat = page == 0 ? 1 : -1
            let start = board.coordinate(withNormalizedOffset: CGVector(dx: 0.5 + 0.33 * direction, dy: 0.77))
            let end = board.coordinate(withNormalizedOffset: CGVector(dx: 0.5 - 0.33 * direction, dy: 0.77))
            start.press(forDuration: 0.1, thenDragTo: end)
        }
        XCTAssertTrue(launched, "The installed Wolves TV icon was not available in SpringBoard")
        // The host verifies that this URL starts in standalone mode after tapping the installed icon.
#else
        let safari = XCUIApplication(bundleIdentifier: "com.apple.Safari")
        safari.activate()
        let menu = safari.menuBars.firstMatch.menuBarItems["File"].firstMatch
        XCTAssertTrue(menu.waitForExistence(timeout: 45), "Safari File menu is available")
        menu.click()
        let dock = safari.menuItems.matching(NSPredicate(format: "title BEGINSWITH[c] 'Add to Dock' OR label BEGINSWITH[c] 'Add to Dock'")).firstMatch
        XCTAssertTrue(dock.waitForExistence(timeout: 15), "Safari offers Add to Dock")
        dock.click()
        let confirm = safari.buttons["Add"].firstMatch
        XCTAssertTrue(confirm.waitForExistence(timeout: 20), "The Add to Dock confirmation is visible")
        confirm.click()
        // The host process checks the actual login user's Applications folder.
#endif
        let photo = XCTAttachment(screenshot: XCUIScreen.main.screenshot())
        photo.name = "Installed Wolves TV"
        photo.lifetime = .keepAlways
        self.add(photo)
    }
}
