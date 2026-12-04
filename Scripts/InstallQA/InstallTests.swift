import XCTest
final class InstallTests: XCTestCase {
    func testInstall() throws {
        continueAfterFailure = false
#if os(iOS)
        let safari = XCUIApplication(bundleIdentifier: "com.apple.mobilesafari")
        safari.activate()
        for name in ["Continue", "Not Now", "Start Browsing"] {
            let item = safari.buttons[name].firstMatch
            if item.exists && item.isHittable { item.tap() }
        }
        let share = safari.buttons.matching(NSPredicate(format: "label CONTAINS[c] 'Share'")).firstMatch
        if !share.waitForExistence(timeout: 8) {
            let more = safari.buttons.matching(NSPredicate(format: "label CONTAINS[c] 'More' OR label CONTAINS[c] 'Page Menu'")).firstMatch
            XCTAssertTrue(more.waitForExistence(timeout: 6), safari.debugDescription)
            more.tap()
        }
        XCTAssertTrue(share.waitForExistence(timeout: 6), safari.debugDescription)
        share.tap()
        let home = safari.descendants(matching: .any).matching(NSPredicate(format: "label ==[c] 'Add to Home Screen'")).firstMatch
        for _ in 0..<5 {
            if home.exists && home.isHittable { break }
            safari.swipeUp()
        }
        XCTAssertTrue(home.exists && home.isHittable, safari.debugDescription)
        home.tap()
        let confirm = safari.buttons["Add"].firstMatch
        XCTAssertTrue(confirm.waitForExistence(timeout: 8), safari.debugDescription)
        confirm.tap()
        XCUIDevice.shared.press(.home)
        let board = XCUIApplication(bundleIdentifier: "com.apple.springboard")
        let icon = board.icons.matching(NSPredicate(format: "label CONTAINS[c] 'Wolves TV'")).firstMatch
        for _ in 0..<4 {
            if icon.exists && icon.isHittable { break }
            board.swipeLeft()
        }
        XCTAssertTrue(icon.exists && icon.isHittable, board.debugDescription)
        icon.tap()
        XCTAssertTrue(XCUIApplication(bundleIdentifier: "com.apple.webapp").wait(for: .runningForeground, timeout: 12))
#else
        let safari = XCUIApplication(bundleIdentifier: "com.apple.Safari")
        safari.activate()
        let menu = safari.menuBars.menuBarItems["File"]
        XCTAssertTrue(menu.waitForExistence(timeout: 15), safari.debugDescription)
        menu.click()
        let dock = safari.menuItems.matching(NSPredicate(format: "title BEGINSWITH[c] 'Add to Dock' OR label BEGINSWITH[c] 'Add to Dock'")).firstMatch
        XCTAssertTrue(dock.waitForExistence(timeout: 6), safari.debugDescription)
        dock.click()
        let confirm = safari.buttons["Add"].firstMatch
        XCTAssertTrue(confirm.waitForExistence(timeout: 10), safari.debugDescription)
        confirm.click()
        let apps = FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent("Applications")
        let exists = NSPredicate { _,_ in
            (try? FileManager.default.contentsOfDirectory(atPath: apps.path))?.contains {
                $0.lowercased().contains("wolves tv") && $0.hasSuffix(".app")
            } == true
        }
        XCTAssertEqual(XCTWaiter.wait(for: [XCTNSPredicateExpectation(predicate: exists, object: nil)], timeout: 15), .completed)
#endif
        let photo = XCTAttachment(screenshot: XCUIScreen.main.screenshot())
        photo.name = "Installed Wolves TV"
        photo.lifetime = .keepAlways
        add(photo)
    }
}
