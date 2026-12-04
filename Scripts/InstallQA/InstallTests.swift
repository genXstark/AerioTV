import XCTest
final class InstallTests: XCTestCase {
    func testInstall() throws {
        continueAfterFailure = false
#if os(iOS)
        let safari = XCUIApplication(bundleIdentifier: "com.apple.mobilesafari")
        let host = XCUIApplication()
        let library = safari.buttons["Playlist"]
        host.launch()
        let open = host.buttons["Open Wolves TV in Safari"]
        XCTAssertTrue(open.waitForExistence(timeout: 20), host.debugDescription)
        for _ in 0..<2 {
            if library.exists && library.isHittable { break }
            host.activate()
            open.tap()
            XCTAssertTrue(safari.wait(for: .runningForeground, timeout: 55), safari.debugDescription)
            let limit = Date().addingTimeInterval(45)
            repeat {
                if library.waitForExistence(timeout: 2) && library.isHittable { break }
                for name in ["Continue", "Not Now", "Start Browsing"] {
                    let item = safari.buttons[name].firstMatch
                    if item.exists && item.isHittable { item.tap() }
                }
            } while Date() < limit
        }
        XCTAssertTrue(library.exists && library.isHittable, safari.debugDescription)
        func action(_ name: String) -> XCUIElement {
            safari.descendants(matching: .any).matching(NSPredicate(format: "label ==[c] %@", name)).firstMatch
        }
        let share = safari.descendants(matching: .any).matching(
            NSPredicate(format: "label IN[c] %@", ["Share", "Share…", "Share...", "Share Page"] as NSArray)
        ).firstMatch
        let more = safari.buttons["More"].firstMatch
        // On first launch the toolbar button dismisses a Safari tip before it opens the menu.
        for _ in 0..<3 {
            if share.exists && share.isHittable { break }
            XCTAssertTrue(more.waitForExistence(timeout: 8), safari.debugDescription)
            more.tap()
            if share.waitForExistence(timeout: 3) && share.isHittable { break }
        }
        XCTAssertTrue(share.exists && share.isHittable, safari.debugDescription)
        share.tap()
        let home = action("Add to Home Screen")
        let springboard = XCUIApplication(bundleIdentifier: "com.apple.springboard")
        let systemHome = springboard.descendants(matching: .any).matching(
            NSPredicate(format: "label ==[c] 'Add to Home Screen'")
        ).firstMatch
        func visible(_ item: XCUIElement) -> Bool { item.exists && item.isHittable }
        for _ in 0..<5 {
            if visible(home) || visible(systemHome) { break }
            let expand = action("View More")
            if visible(expand) { expand.tap() } else { safari.swipeUp() }
        }
        XCTAssertTrue(visible(home) || visible(systemHome), safari.debugDescription)
        (visible(home) ? home : systemHome).tap()
        let standalone = safari.switches["Open as Web App"].firstMatch
        if standalone.exists && standalone.isHittable && standalone.value as? String == "0" { standalone.tap() }
        let addButton = safari.buttons["Add"].firstMatch
        let systemAdd = springboard.buttons["Add"].firstMatch
        let addDeadline = Date().addingTimeInterval(15)
        while !visible(addButton) && !visible(systemAdd) && Date() < addDeadline { Thread.sleep(forTimeInterval: 0.3) }
        XCTAssertTrue(visible(addButton) || visible(systemAdd), safari.debugDescription)
        (visible(addButton) ? addButton : systemAdd).tap()
        if !safari.wait(for: .runningBackground, timeout: 2) { XCUIDevice.shared.press(.home) }
        let board = XCUIApplication(bundleIdentifier: "com.apple.springboard")
        let icon = board.icons.matching(NSPredicate(format: "label CONTAINS[c] 'Wolves TV'")).firstMatch
        for _ in 0..<4 {
            if icon.exists && icon.isHittable { break }
            board.swipeLeft()
        }
        XCTAssertTrue(icon.exists && icon.isHittable, board.debugDescription)
        icon.tap()
        // The host verifies that this URL starts in standalone mode after tapping the installed icon.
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
        // The host process checks the actual login user's Applications folder.
#endif
        let photo = XCTAttachment(screenshot: XCUIScreen.main.screenshot())
        photo.name = "Installed Wolves TV"
        photo.lifetime = .keepAlways
        self.add(photo)
    }
}
