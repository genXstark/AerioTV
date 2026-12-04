import XCTest
final class InstallTests: XCTestCase {
    func testInstall() throws {
        continueAfterFailure = false
#if os(iOS)
        let safari = XCUIApplication(bundleIdentifier: "com.apple.mobilesafari")
        safari.launch()
        for name in ["Continue", "Not Now", "Start Browsing"] {
            let item = safari.buttons[name].firstMatch
            if item.exists && item.isHittable { item.tap() }
        }
        func action(_ name: String) -> XCUIElement {
            safari.descendants(matching: .any).matching(
                NSPredicate(format: "label ==[c] %@", name)
            ).firstMatch
        }
        let address = safari.descendants(matching: .any).matching(
            NSPredicate(format: "label ==[c] 'Address' OR label ==[c] 'Address and Search' OR placeholderValue CONTAINS[c] 'website'")
        ).firstMatch
        XCTAssertTrue(address.waitForExistence(timeout: 15), safari.debugDescription)
        address.tap()
        let field = safari.textFields.firstMatch
        XCTAssertTrue(field.waitForExistence(timeout: 8), safari.debugDescription)
        field.typeText("http://127.0.0.1:18734/\n")
        XCTAssertTrue(safari.buttons["Playlist"].waitForExistence(timeout: 20), safari.debugDescription)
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
        add(photo)
    }
}
