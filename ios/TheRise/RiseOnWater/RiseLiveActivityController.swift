import ActivityKit
import Foundation

@MainActor
final class RiseLiveActivityController {
    static let shared = RiseLiveActivityController()

    private var activity: Activity<RiseOnWaterAttributes>?

    private init() {}

    // An update, Exit and a second Start can arrive before the first
    // ActivityKit call returns. Preserve the web session's ordering.
    private var lastOperation: Task<Void, Never>?
    private func enqueue(_ operation: @escaping @MainActor () async -> Void) {
        let previous = lastOperation
        lastOperation = Task {
            await previous?.value
            await operation()
        }
    }

    // Sessions are in memory. A fresh page (including crash recovery)
    // starts with no session and must clear any previous Lock Screen card.
    func resetSession() {
        enqueue { await self.end() }
    }

    /// Entry point for WKScriptMessage.body. Anything malformed is ignored:
    /// the Lock Screen card is a convenience, never the source of truth.
    func handle(_ body: Any) {
        guard let payload = body as? [String: Any],
              let action = payload["action"] as? String else {
            return
        }
        switch action {
        case "start", "update":
            guard let state = Self.contentState(from: payload) else { return }
            enqueue { await self.show(state) }
        case "end":
            resetSession()
        default:
            return
        }
    }

    // MARK: - ActivityKit

    private func show(_ state: RiseOnWaterAttributes.ContentState) async {
        let content = ActivityContent(state: state, staleDate: Self.staleDate(for: state))
        if let activity, activity.activityState == .active || activity.activityState == .stale {
            await activity.update(content)
            return
        }
        activity = nil
        guard ActivityAuthorizationInfo().areActivitiesEnabled else { return }
        do {
            activity = try Activity.request(
                attributes: RiseOnWaterAttributes(startedAt: Date()),
                content: content,
                pushType: nil
            )
        } catch {
            // Too many activities, Live Activities switched off for the app,
            // or the app is in the background. The in-app view is unaffected.
            activity = nil
        }
    }

    private func end() async {
        let running = activity.map { [$0] } ?? Activity<RiseOnWaterAttributes>.activities
        activity = nil
        for item in running {
            await item.end(nil, dismissalPolicy: .immediate)
        }
    }

    // MARK: - Parsing

    /// The next boundary of the window: the window start for a "before"
    /// post, the window end for a "during" one. Passing it marks the content
    /// stale, which makes the system redraw the card while the phone is
    /// locked and the page cannot post.
    ///
    /// There is only one stale date, so only one redraw is promised. A
    /// "during" post gets its redraw at the window end, where the card says
    /// the window has passed. A "before" post gets its redraw at the window
    /// start and none at the end, so from that redraw the card prints the
    /// time the window ends rather than a countdown nothing would stop at
    /// zero; the running "Ends in" countdown comes back with the page's next
    /// post. PrimeWindowCountdown reads the posted state and isStale by
    /// exactly this rule - change the two together. A closed water, or any
    /// other state, has no boundary to redraw at.
    static func staleDate(for state: RiseOnWaterAttributes.ContentState) -> Date? {
        let fallback = Date().addingTimeInterval(4 * 60 * 60)
        switch state.primeWindowState {
        case "before": return state.primeWindowStart ?? fallback
        case "during": return state.primeWindowEnd ?? fallback
        default: return fallback
        }
    }

    static func contentState(from payload: [String: Any]) -> RiseOnWaterAttributes.ContentState? {
        guard let waterId = payload["waterId"] as? String, !waterId.isEmpty,
              let waterName = payload["waterName"] as? String else {
            return nil
        }
        return RiseOnWaterAttributes.ContentState(
            waterId: waterId,
            waterName: waterName,
            primeWindowState: payload["primeWindowState"] as? String ?? "unknown",
            primeWindowStart: date(payload["primeWindowStart"]),
            primeWindowEnd: date(payload["primeWindowEnd"]),
            flow: payload["flow"] as? String ?? "",
            flowSource: payload["flowSource"] as? String ?? "unavailable",
            temp: payload["temp"] as? String ?? "",
            tempSource: payload["tempSource"] as? String ?? "unavailable",
            nextFly: payload["nextFly"] as? String ?? "",
            fishToday: (payload["fishToday"] as? NSNumber)?.intValue ?? 0,
            closedLabel: closedLine(payload["closedLabel"])
        )
    }

    /// One short line for the Lock Screen, or nil when the page sent none.
    private static func closedLine(_ value: Any?) -> String? {
        guard let text = value as? String else { return nil }
        let line = text.components(separatedBy: .newlines).joined(separator: " ")
            .trimmingCharacters(in: .whitespaces)
        return line.isEmpty ? nil : String(line.prefix(40))
    }

    private static let isoWithFraction: ISO8601DateFormatter = {
        let formatter = ISO8601DateFormatter()
        formatter.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
        return formatter
    }()

    private static let isoPlain = ISO8601DateFormatter()

    private static func date(_ value: Any?) -> Date? {
        guard let text = value as? String, !text.isEmpty else { return nil }
        return isoWithFraction.date(from: text) ?? isoPlain.date(from: text)
    }
}
