import XCTest

/// Drives Mobile Safari in the simulator from a list of actions, so a recording shows real scrolls and taps.
///
/// Actions come from SIM_ACTIONS (pass it as TEST_RUNNER_SIM_ACTIONS to xcodebuild), separated by ";". They start
/// once the file named by SIM_GO_FILE exists, so the recorder is running first.
///   wait:<seconds>                  pause
///   drag:up|down:<points>:<seconds> a slow scroll with no fling; up moves down the page. Over about 520 points it is
///                                   several drags with a short rest between them
///   tap:<label>                     tap the first visible element whose label contains <label>
///   type:<text>                     type into the focused field (demo text only)
/// Every touch prints an EVT line that `sim_take.py events` turns into the edit's touch overlay.
final class SafariActions: XCTestCase {
    func testRun() throws {
        let env = ProcessInfo.processInfo.environment
        let actions = (env["SIM_ACTIONS"] ?? "wait:1").split(separator: ";").map(String.init)
        let safari = XCUIApplication(bundleIdentifier: "com.apple.mobilesafari")
        safari.activate()
        let page = safari.webViews.firstMatch
        XCTAssertTrue(page.waitForExistence(timeout: 20), "no web view in Safari")
        print("SIMDRIVER ready")
        if let go = env["SIM_GO_FILE"] {
            let deadline = Date().addingTimeInterval(60)
            while !FileManager.default.fileExists(atPath: go) && Date() < deadline { Thread.sleep(forTimeInterval: 0.05) }
        }
        let start = Date()
        func event(_ name: String, _ point: CGPoint) {
            print(String(format: "EVT wall=%.3f song=%.3f %@ x=%.0f y=%.0f", Date().timeIntervalSince1970,
                         Date().timeIntervalSince(start), name, point.x, point.y))
        }
        for (n, action) in actions.enumerated() {
            let parts = action.split(separator: ":").map(String.init)
            switch parts[0] {
            case "wait":
                Thread.sleep(forTimeInterval: Double(parts[1]) ?? 1)
            case "drag":
                // Press-drags at constant speed with a hold at the end, so nothing flings. Every touch stays clear of the
                // status bar, Safari's toolbar and the home bar: a drag from the home bar leaves Safari. A scroll longer
                // than that area is several drags, the way a thumb does it.
                let points = CGFloat(Double(parts[2]) ?? 400)
                let speed = points / CGFloat(Double(parts[3]) ?? 2)
                let frame = page.frame
                let top = frame.height * 0.16, bottom = frame.height * 0.76
                let count = max(1, Int((points / (bottom - top)).rounded(.up)))
                let step = points / CGFloat(count)
                let middle = (top + bottom) / 2, sign: CGFloat = parts[1] == "down" ? -1 : 1
                for part in 1...count {
                    let from = page.coordinate(withNormalizedOffset: .zero)
                        .withOffset(CGVector(dx: frame.width / 2, dy: middle + sign * step / 2))
                    let to = from.withOffset(CGVector(dx: 0, dy: -sign * step))
                    let name = count == 1 ? "drag\(n)" : "drag\(n)-\(part)"
                    event("\(name).start", from.screenPoint)
                    from.press(forDuration: 0.05, thenDragTo: to, withVelocity: XCUIGestureVelocity(speed), thenHoldForDuration: 0.1)
                    event("\(name).end", to.screenPoint)
                }
                XCTAssertEqual(safari.state, .runningForeground, "the drag left Safari")
            case "tap":
                let match = NSPredicate(format: "label CONTAINS[c] %@", parts[1])
                let found = page.descendants(matching: .any).matching(match)
                let hits = (0..<min(found.count, 20)).map { found.element(boundBy: $0) }.filter { $0.isHittable }
                guard let hit = hits.first else {
                    print(page.debugDescription.prefix(6000))
                    XCTFail("nothing tappable labelled \(parts[1])")
                    continue
                }
                event("tap\(n)", CGPoint(x: hit.frame.midX, y: hit.frame.midY))
                hit.tap()
            case "type":
                safari.typeText(parts[1])
            default:
                XCTFail("unknown action \(action)")
            }
        }
    }
}
