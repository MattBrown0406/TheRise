import Foundation
import UserNotifications
import BackgroundTasks

/// The UserNotifications and BackgroundTasks half of alerts for saved waters.
/// Every decision - what a rule is, whether a reading is current, whether a
/// water has already alerted today, when a great-day alert fires - is made in
/// RiseAlerts, which is Foundation-only and tested off-device. This file only
/// carries those decisions out.
enum RiseNotifications {
    private static let userAgent = "The Rise iOS/1.0 (Central Oregon fly-fishing companion)"

    // MARK: Permission

    static func authorizationStatusString() async -> String {
        let settings = await UNUserNotificationCenter.current().notificationSettings()
        switch settings.authorizationStatus {
        case .authorized, .ephemeral:
            return "granted"
        case .provisional:
            return "provisional"
        case .denied:
            return "denied"
        case .notDetermined:
            return "notDetermined"
        @unknown default:
            return "unknown"
        }
    }

    private static func canDeliver() async -> Bool {
        let status = await authorizationStatusString()
        return status == "granted" || status == "provisional"
    }

    // MARK: Rules from the web layer

    /// Stores the rules, withdraws great-day notifications for waters that no
    /// longer want them, and asks for permission only when the angler has
    /// just turned an alert on and iOS has never asked. Returns the
    /// permission status for the page to show.
    static func applyRules(_ rules: [RiseAlertRule], requestPermission: Bool) async -> String {
        RiseAlerts.saveRules(rules)
        let center = UNUserNotificationCenter.current()
        let wanted = Set(rules.filter { $0.greatDay != nil }.map { $0.waterId })
        let pending = await center.pendingNotificationRequests()
        let withdrawn = pending.map { $0.identifier }.filter { identifier in
            guard identifier.hasPrefix("greatday.") else { return false }
            return !wanted.contains(where: { identifier.hasPrefix(RiseAlerts.greatDayPrefix(waterId: $0)) })
        }
        if !withdrawn.isEmpty {
            center.removePendingNotificationRequests(withIdentifiers: withdrawn)
        }

        var status = await authorizationStatusString()
        if requestPermission && !rules.isEmpty && status == "notDetermined" {
            _ = try? await center.requestAuthorization(options: [.alert, .sound])
            status = await authorizationStatusString()
        }
        scheduleFlowCheck()
        return status
    }

    // MARK: Great day ahead

    /// Replaces each water's pending great-day notifications with the ones
    /// this plan calls for. A water the plan does not mention is left alone.
    static func scheduleGreatDays(_ plans: [RiseGreatDayPlan], now: Date = Date()) async {
        guard await canDeliver() else { return }
        let center = UNUserNotificationCenter.current()
        let thresholds = Dictionary(
            RiseAlerts.loadRules().compactMap { rule in rule.greatDay.map { (rule.waterId, $0.threshold) } },
            uniquingKeysWith: { first, _ in first }
        )
        let pending = await center.pendingNotificationRequests().map { $0.identifier }
        for plan in plans {
            guard let threshold = thresholds[plan.waterId] else { continue }
            let prefix = RiseAlerts.greatDayPrefix(waterId: plan.waterId)
            let planned = RiseAlerts.greatDayNotifications(plan: plan, threshold: threshold, now: now)
            // Adding a request replaces a pending one with the same
            // identifier, so only days the new plan no longer holds are
            // withdrawn; removing and re-adding the same identifiers raced.
            let keep = Set(planned.map { $0.identifier })
            let stale = pending.filter { $0.hasPrefix(prefix) && !keep.contains($0) }
            if !stale.isEmpty {
                center.removePendingNotificationRequests(withIdentifiers: stale)
            }
            for notification in planned {
                // The fire date is an instant (6 PM Pacific). A time interval
                // fires at that instant wherever the phone is; calendar
                // components with no time zone floated with the device's zone.
                let trigger = UNTimeIntervalNotificationTrigger(timeInterval: max(1, notification.fireDate.timeIntervalSince(now)), repeats: false)
                let request = UNNotificationRequest(identifier: notification.identifier, content: content(for: notification), trigger: trigger)
                try? await center.add(request)
            }
        }
    }

    private static func content(for planned: RisePlannedNotification) -> UNMutableNotificationContent {
        let content = UNMutableNotificationContent()
        content.title = planned.title
        content.body = planned.body
        content.sound = .default
        return content
    }

    // MARK: Flow in range (background)

    /// Must be called before application(_:didFinishLaunchingWithOptions:)
    /// returns; BGTaskScheduler refuses registrations after launch.
    static func registerBackgroundTasks() {
        BGTaskScheduler.shared.register(forTaskWithIdentifier: RiseAlerts.flowCheckTaskIdentifier, using: nil) { task in
            guard let refresh = task as? BGAppRefreshTask else {
                task.setTaskCompleted(success: false)
                return
            }
            handleFlowCheck(refresh)
        }
    }

    /// Asks iOS for the next background check. iOS decides when it runs -
    /// earliestBeginDate is a floor, not a schedule - and may not run it at
    /// all if Background App Refresh is off. With no flow rule there is
    /// nothing to check, and any pending request is withdrawn.
    static func scheduleFlowCheck() {
        let hasFlowRule = RiseAlerts.loadRules().contains { $0.flow != nil }
        guard hasFlowRule else {
            BGTaskScheduler.shared.cancel(taskRequestWithIdentifier: RiseAlerts.flowCheckTaskIdentifier)
            return
        }
        let request = BGAppRefreshTaskRequest(identifier: RiseAlerts.flowCheckTaskIdentifier)
        request.earliestBeginDate = Date(timeIntervalSinceNow: 2 * 3600)
        do {
            try BGTaskScheduler.shared.submit(request)
        } catch {
            // The simulator, or Background App Refresh turned off: the next
            // launch or trip to the background asks again.
        }
    }

    private static func handleFlowCheck(_ task: BGAppRefreshTask) {
        scheduleFlowCheck()
        let work = Task {
            let finished = await runFlowCheck()
            task.setTaskCompleted(success: finished)
        }
        task.expirationHandler = {
            work.cancel()
        }
    }

    /// Batch the federal sites and read Oregon's per-station pages in
    /// parallel, keeping the same ten-second timeout for each service.
    private static func fetchFlows(sites: Set<String>, now: Date) async -> [String: RiseFlowReading] {
        var requests: [(url: URL, oregonSite: String?)] = []
        let oregon = sites.intersection(RiseAlerts.oregonSites.values)
        if let url = RiseAlerts.usgsURL(sites: sites.subtracting(oregon).sorted()) {
            requests.append((url, nil))
        }
        for site in oregon {
            if let url = RiseAlerts.oregonURL(site: site) { requests.append((url, site)) }
        }
        return await withTaskGroup(of: [String: RiseFlowReading].self) { group in
            for (url, site) in requests {
                var request = URLRequest(url: url, timeoutInterval: 10)
                request.setValue(userAgent, forHTTPHeaderField: "User-Agent")
                request.setValue(site == nil ? "application/json" : "text/html", forHTTPHeaderField: "Accept")
                group.addTask { [request] in
                    guard let (data, response) = try? await URLSession.shared.data(for: request),
                          let http = response as? HTTPURLResponse, (200..<300).contains(http.statusCode) else { return [:] }
                    if let site {
                        guard let reading = RiseAlerts.parseOregonFlow(data, site: site, now: now) else { return [:] }
                        return [site: reading]
                    }
                    return RiseAlerts.parseUsgsFlows(data, now: now).filter { sites.contains($0.key) && !oregon.contains($0.key) }
                }
            }
            var readings: [String: RiseFlowReading] = [:]
            for await result in group { readings.merge(result, uniquingKeysWith: { first, _ in first }) }
            return readings
        }
    }

    @discardableResult
    static func runFlowCheck(now: Date = Date()) async -> Bool {
        let rules = RiseAlerts.loadRules().filter { $0.flow != nil && RiseAlerts.isValidSiteId($0.site) }
        guard !rules.isEmpty else { return true }
        guard await canDeliver() else { return true }
        let sites = Set(rules.map { RiseAlerts.oregonSites[$0.waterId] ?? $0.site })
        let readings = await fetchFlows(sites: sites, now: now)

        var state = RiseAlerts.loadFlowState()
        var completed = true
        for rule in rules {
            if Task.isCancelled {
                completed = false
                break
            }
            let site = RiseAlerts.oregonSites[rule.waterId] ?? rule.site
            guard let flow = rule.flow, let reading = readings[site] else { continue }
            let key = RiseAlerts.flowStateKey(waterId: rule.waterId, flow: flow)
            let decision = RiseAlerts.flowDecision(flow: flow, reading: reading, previous: state[key], now: now)
            if decision.notify {
                let planned = RiseAlerts.flowNotification(rule: rule, flow: flow, reading: reading)
                // A nil trigger delivers now.
                let notification = UNNotificationRequest(identifier: planned.identifier, content: content(for: planned), trigger: nil)
                do {
                    try await UNUserNotificationCenter.current().add(notification)
                } catch {
                    // A failed enqueue must not consume the day's alert.
                    completed = false
                    continue
                }
            }
            state[key] = decision.state
        }
        RiseAlerts.saveFlowState(RiseAlerts.prunedFlowState(state, rules: rules))
        return completed
    }
}
