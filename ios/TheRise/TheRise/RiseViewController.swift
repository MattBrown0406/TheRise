import UIKit
import WebKit
import RevenueCat

/// WKUserContentController holds its message handlers strongly. Registering the
/// view controller directly made it own itself through the web view's
/// configuration, so deinit never ran and the handlers were never removed. This
/// proxy holds the real handler weakly and breaks that cycle.
final class RiseScriptMessageProxy: NSObject, WKScriptMessageHandler {
    private weak var target: WKScriptMessageHandler?

    init(target: WKScriptMessageHandler) {
        self.target = target
    }

    func userContentController(_ userContentController: WKUserContentController, didReceive message: WKScriptMessage) {
        target?.userContentController(userContentController, didReceive: message)
    }
}

/// URLSession follows a redirect to any host unless the task's delegate
/// refuses it, so checking the allow-list on the first hop alone let an
/// allowed host send the data bridge anywhere. This is handed to each bridge
/// request and holds every redirect to the same rule as the first URL. A
/// refused redirect ends the request on the redirect's own 3xx status, which
/// the page is told is an error.
final class RiseFetchRedirectGuard: NSObject, URLSessionTaskDelegate {
    private let allowedHosts: Set<String>

    init(allowedHosts: Set<String>) {
        self.allowedHosts = allowedHosts
    }

    func urlSession(
        _ session: URLSession,
        task: URLSessionTask,
        willPerformHTTPRedirection response: HTTPURLResponse,
        newRequest request: URLRequest,
        completionHandler: @escaping @Sendable (URLRequest?) -> Void
    ) {
        let allowed = RiseWatchValidation.isAllowedFetchURL(request.url, hosts: allowedHosts)
        completionHandler(allowed ? request : nil)
    }
}

final class RiseViewController: UIViewController, WKNavigationDelegate, WKScriptMessageHandler, PurchasesDelegate {
    private let photoSchemeHandler = RisePhotoSchemeHandler()

    /// The teal the Today hero, the Waters header and LaunchScreen.storyboard
    /// all paint (#155A6B). The window sits behind a web view that paints its
    /// own background, so this is only ever seen for the frame before the page
    /// draws - which is exactly why it has to match the launch screen.
    private static let shellTeal = UIColor(red: 0.086, green: 0.353, blue: 0.420, alpha: 1)

    /// Set from the web layer whenever the visible screen changes. Today and
    /// Waters put teal under the status bar and need light glyphs; the other
    /// four screens are paper and need dark ones.
    private var statusBarStyle: UIStatusBarStyle = .lightContent

    /// Alert messages are carried out one after another, in the order the page
    /// sent them. Separate Tasks ran unordered, so a "scheduleGreatDays" could
    /// read the rules from disk before the "setRules" sent just ahead of it had
    /// written them.
    private var alertsWork: Task<Void, Never>?

    override var preferredStatusBarStyle: UIStatusBarStyle {
        statusBarStyle
    }

    private lazy var webView: WKWebView = {
        let configuration = WKWebViewConfiguration()
        configuration.defaultWebpagePreferences.allowsContentJavaScript = true
        let messageProxy = RiseScriptMessageProxy(target: self)
        configuration.userContentController.add(messageProxy, name: "riseSubscription")
        configuration.userContentController.add(messageProxy, name: "riseData")
        configuration.userContentController.add(messageProxy, name: "riseStore")
        configuration.userContentController.add(messageProxy, name: "riseChrome")
        configuration.userContentController.add(messageProxy, name: "riseAlerts")
        configuration.userContentController.add(messageProxy, name: "riseWatch")
        configuration.userContentController.add(messageProxy, name: "riseLiveActivity")
        configuration.setURLSchemeHandler(photoSchemeHandler, forURLScheme: RisePhotoSchemeHandler.scheme)

        let webView = WKWebView(frame: .zero, configuration: configuration)
        webView.navigationDelegate = self
        webView.allowsBackForwardNavigationGestures = false
        webView.isOpaque = false
        webView.backgroundColor = Self.shellTeal
        webView.scrollView.backgroundColor = Self.shellTeal
        // The web view now spans the whole window, so WebKit must not add its
        // own safe-area content inset on top of the padding the page already
        // derives from env(safe-area-inset-*).
        webView.scrollView.contentInsetAdjustmentBehavior = .never
        return webView
    }()

    deinit {
        webView.configuration.userContentController.removeScriptMessageHandler(forName: "riseSubscription")
        webView.configuration.userContentController.removeScriptMessageHandler(forName: "riseData")
        webView.configuration.userContentController.removeScriptMessageHandler(forName: "riseStore")
        webView.configuration.userContentController.removeScriptMessageHandler(forName: "riseChrome")
        webView.configuration.userContentController.removeScriptMessageHandler(forName: "riseAlerts")
        webView.configuration.userContentController.removeScriptMessageHandler(forName: "riseWatch")
        webView.configuration.userContentController.removeScriptMessageHandler(forName: "riseLiveActivity")
    }

    override func viewDidLoad() {
        super.viewDidLoad()
        view.backgroundColor = Self.shellTeal
        // Renewals, expiries, refunds and Ask to Buy approvals arrive here
        // while the app is open, instead of only on the next status check.
        Purchases.shared.delegate = self
        view.addSubview(webView)
        webView.translatesAutoresizingMaskIntoConstraints = false
        // Pinned to the view, not the safe area. Pinning to safeAreaLayoutGuide
        // left a ~59pt band of the view's own background above a teal header on
        // every notched iPhone, and the launch screen is teal, so the app
        // opened teal -> band -> teal. The page handles the insets itself: the
        // viewport is viewport-fit=cover and every screen's top block and the
        // tab bar pad with env(safe-area-inset-*).
        NSLayoutConstraint.activate([
            webView.leadingAnchor.constraint(equalTo: view.leadingAnchor),
            webView.trailingAnchor.constraint(equalTo: view.trailingAnchor),
            webView.topAnchor.constraint(equalTo: view.topAnchor),
            webView.bottomAnchor.constraint(equalTo: view.bottomAnchor)
        ])
        loadRiseApp()
    }

    private func loadRiseApp() {
        guard let url = Bundle.main.url(forResource: "the-rise-app", withExtension: "html", subdirectory: "Web") else {
            assertionFailure("Missing bundled The Rise HTML app.")
            return
        }
        let accessURL = url.deletingLastPathComponent()
        // Watch catches wait for didFinish; a page mid-load cannot take them.
        RiseLiveActivityController.shared.resetSession()
        RiseWatchBridge.shared.pageWillLoad()
        webView.loadFileURL(url, allowingReadAccessTo: accessURL)
    }

    func userContentController(_ userContentController: WKUserContentController, didReceive message: WKScriptMessage) {
        if message.name == "riseData" {
            handleDataFetchMessage(message)
            return
        }

        if message.name == "riseStore" {
            handleStoreMessage(message)
            return
        }

        if message.name == "riseChrome" {
            handleChromeMessage(message)
            return
        }

        if message.name == "riseAlerts" {
            handleAlertsMessage(message)
            return
        }

        if message.name == "riseLiveActivity" {
            RiseLiveActivityController.shared.handle(message.body)
            return
        }
        if message.name == "riseWatch" {
            RiseWatchBridge.shared.handlePageMessage(message.body)
            return
        }

        guard let payload = message.body as? [String: Any],
              let action = payload["action"] as? String else {
            sendSubscriptionResult(action: nil, status: "error", message: "The purchase request was incomplete.")
            return
        }

        switch action {
        case "status":
            let requestId = payload["requestId"] as? String
            Task { await refreshSubscriptionStatus(requestId: requestId) }
        case "purchase":
            let plan = (payload["plan"] as? String) ?? "annual"
            Task { await purchaseSubscription(plan: plan) }
        case "restore":
            Task { await restorePurchases() }
        default:
            sendSubscriptionResult(action: action, status: "error", message: "Unknown purchase action.")
        }
    }

    private func refreshSubscriptionStatus(requestId: String?) async {
        do {
            let customerInfo = try await Purchases.shared.customerInfo()
            let prices = await localizedSubscriptionPrices()
            sendSubscriptionResult(
                action: "status",
                status: hasProAccess(customerInfo) ? "active" : "inactive",
                message: hasProAccess(customerInfo) ? "The Rise Pro is active." : "The Rise Pro is not active yet.",
                prices: prices, requestId: requestId
            )
        } catch {
            sendSubscriptionResult(action: "status", status: "error", message: "Could not check subscription status.", requestId: requestId)
        }
    }

    private func purchaseSubscription(plan: String) async {
        do {
            let offerings = try await Purchases.shared.offerings()
            guard let offering = offerings.offering(identifier: SubscriptionConfig.RevenueCat.defaultOfferingIdentifier) ?? offerings.current else {
                sendSubscriptionResult(action: "purchase", status: "error", message: "The Rise Pro offering is not available yet.")
                return
            }

            guard let package = package(for: plan, in: offering) else {
                sendSubscriptionResult(action: "purchase", status: "error", message: "The selected subscription package is not available yet.")
                return
            }

            let result = try await Purchases.shared.purchase(package: package)
            if result.userCancelled {
                sendSubscriptionResult(action: "purchase", status: "cancelled", message: "Purchase cancelled.")
                return
            }

            sendSubscriptionResult(
                action: "purchase",
                status: hasProAccess(result.customerInfo) ? "active" : "inactive",
                message: hasProAccess(result.customerInfo) ? "The Rise Pro is active." : "Purchase finished, but Pro access was not confirmed yet."
            )
        } catch {
            // The async purchase API reports a dismissed payment sheet by
            // throwing purchaseCancelledError, not through userCancelled, so
            // closing the sheet used to read "Purchase failed. Please try again."
            if let code = error as? ErrorCode, code == .purchaseCancelledError {
                sendSubscriptionResult(action: "purchase", status: "cancelled", message: "Purchase cancelled.")
            } else if let code = error as? ErrorCode, code == .paymentPendingError {
                // Ask to Buy, or a payment the bank still has to approve. This
                // used to read "Purchase failed. Please try again." and invite a
                // second request. Approval arrives later through the delegate.
                sendSubscriptionResult(
                    action: "purchase",
                    status: "pending",
                    message: "Your purchase is waiting for approval. Pro unlocks here as soon as it is approved."
                )
            } else {
                sendSubscriptionResult(action: "purchase", status: "error", message: "Purchase failed. Please try again.")
            }
        }
    }

    private func restorePurchases() async {
        do {
            let customerInfo = try await Purchases.shared.restorePurchases()
            sendSubscriptionResult(
                action: "restore",
                status: hasProAccess(customerInfo) ? "active" : "inactive",
                message: hasProAccess(customerInfo) ? "The Rise Pro has been restored." : "No active The Rise Pro purchase was found."
            )
        } catch {
            sendSubscriptionResult(action: "restore", status: "error", message: "Restore failed. Please try again.")
        }
    }

    /// Pushed by RevenueCat whenever the customer's entitlements change.
    nonisolated func purchases(_ purchases: Purchases, receivedUpdated customerInfo: CustomerInfo) {
        let active = customerInfo.entitlements[SubscriptionConfig.RevenueCat.proEntitlementIdentifier]?.isActive == true
        Task { @MainActor [weak self] in
            self?.sendSubscriptionResult(
                action: "update",
                status: active ? "active" : "inactive",
                message: active ? "The Rise Pro is active." : "The Rise Pro is not active."
            )
        }
    }

    private func package(for plan: String, in offering: Offering) -> Package? {
        let annual = plan == "annual"
        let packageIdentifier = annual
            ? SubscriptionConfig.RevenueCat.annualPackageIdentifier
            : SubscriptionConfig.RevenueCat.monthlyPackageIdentifier
        let productIdentifier = annual
            ? SubscriptionConfig.RevenueCat.annualProductIdentifier
            : SubscriptionConfig.RevenueCat.monthlyProductIdentifier

        return offering.availablePackages.first { $0.identifier == packageIdentifier }
            ?? offering.availablePackages.first { $0.storeProduct.productIdentifier == productIdentifier }
    }

    private func hasProAccess(_ customerInfo: CustomerInfo) -> Bool {
        customerInfo.entitlements[SubscriptionConfig.RevenueCat.proEntitlementIdentifier]?.isActive == true
    }

    private func localizedSubscriptionPrices() async -> [String: String] {
        do {
            let offerings = try await Purchases.shared.offerings()
            guard let offering = offerings.offering(identifier: SubscriptionConfig.RevenueCat.defaultOfferingIdentifier) ?? offerings.current else {
                return [:]
            }

            var prices: [String: String] = [:]
            if let monthly = package(for: "monthly", in: offering) {
                prices["monthly"] = monthly.storeProduct.localizedPriceString
            }
            if let annual = package(for: "annual", in: offering) {
                prices["annual"] = annual.storeProduct.localizedPriceString
            }
            return prices
        } catch {
            return [:]
        }
    }

    /// `action` names the request this answers ("status", "purchase",
    /// "restore") or "update" for a change the store pushed, so the page can
    /// tell a purchase's reply from a background status check.
    private func sendSubscriptionResult(action: String?, status: String, message: String, prices: [String: String] = [:], requestId: String? = nil) {
        var payload: [String: Any] = [
            "status": status,
            "active": status == "active",
            "message": message
        ]
        if let action = action {
            payload["action"] = action
        }
        if let requestId {
            payload["requestId"] = requestId
        }
        if !prices.isEmpty {
            payload["prices"] = prices
        }

        guard let data = try? JSONSerialization.data(withJSONObject: payload),
              let json = String(data: data, encoding: .utf8) else {
            return
        }

        DispatchQueue.main.async { [weak self] in
            self?.webView.evaluateJavaScript("window.riseSubscriptionResult && window.riseSubscriptionResult(\(json));")
        }
    }

    private func handleStoreMessage(_ message: WKScriptMessage) {
        guard let payload = message.body as? [String: Any],
              let action = payload["action"] as? String else {
            return
        }

        switch action {
        case "savePhoto":
            guard let identifier = payload["id"] as? String, let body = payload["body"] as? String else { return }
            let ok = RiseStore.savePhoto(identifier: identifier, dataURL: body)
            let result: [String: Any] = ["id": identifier, "ok": ok]
            if let data = try? JSONSerialization.data(withJSONObject: result),
               let json = String(data: data, encoding: .utf8) {
                webView.evaluateJavaScript("window.risePhotoSaveResult && window.risePhotoSaveResult(\(json));")
            }
        case "deletePhoto":
            guard let identifier = payload["id"] as? String else { return }
            RiseStore.deletePhoto(identifier: identifier)
        case "saveLog":
            guard let body = payload["body"] as? String else { return }
            RiseStore.saveLog(body)
        case "exportLog":
            guard let body = payload["body"] as? String else { return }
            presentExport(csv: body)
        default:
            break
        }
    }

    /// The page tells the container which glyph colour the status bar needs for
    /// the screen now on top. An unrecognised or missing value leaves the
    /// current style alone rather than guessing.
    private func handleChromeMessage(_ message: WKScriptMessage) {
        guard let payload = message.body as? [String: Any],
              let requested = payload["statusBar"] as? String else {
            return
        }

        let style: UIStatusBarStyle
        switch requested {
        case "light":
            style = .lightContent
        case "dark":
            style = .darkContent
        default:
            return
        }

        DispatchQueue.main.async { [weak self] in
            guard let self = self, self.statusBarStyle != style else { return }
            self.statusBarStyle = style
            self.setNeedsStatusBarAppearanceUpdate()
        }
    }

    /// Alerts for saved waters. The page sends the rules whenever the angler
    /// changes them ("setRules", with requestPermission when an alert was just
    /// turned on) and the planner's great days for alert waters
    /// ("scheduleGreatDays"); "status" only asks whether notifications are
    /// allowed. RiseAlerts validates everything that arrives here.
    private func handleAlertsMessage(_ message: WKScriptMessage) {
        guard let payload = message.body as? [String: Any],
              let action = payload["action"] as? String else {
            return
        }

        let previous = alertsWork
        switch action {
        case "setRules":
            let rules = RiseAlerts.rules(fromMessage: payload)
            let requestPermission = (payload["requestPermission"] as? Bool) ?? false
            alertsWork = Task { [weak self] in
                await previous?.value
                let status = await RiseNotifications.applyRules(rules, requestPermission: requestPermission)
                self?.sendAlertsResult(["action": "permission", "status": status])
            }
        case "scheduleGreatDays":
            let plans = RiseAlerts.greatDayPlans(fromMessage: payload)
            alertsWork = Task {
                await previous?.value
                await RiseNotifications.scheduleGreatDays(plans)
            }
        case "status":
            alertsWork = Task { [weak self] in
                await previous?.value
                let status = await RiseNotifications.authorizationStatusString()
                self?.sendAlertsResult(["action": "permission", "status": status])
            }
        default:
            break
        }
    }

    private func sendAlertsResult(_ payload: [String: Any]) {
        guard let data = try? JSONSerialization.data(withJSONObject: payload),
              let json = String(data: data, encoding: .utf8) else {
            return
        }
        DispatchQueue.main.async { [weak self] in
            self?.webView.evaluateJavaScript("window.riseAlertsResult && window.riseAlertsResult(\(json));")
        }
    }

    /// Hands the container's copy of the alert rules back to the page, which
    /// adopts them only if its own storage has none - the same recovery the
    /// catch journal gets.
    private func restoreAlertsIfAvailable() {
        let rules = RiseAlerts.loadRules()
        guard !rules.isEmpty,
              let encoded = try? JSONEncoder().encode(rules),
              let list = try? JSONSerialization.jsonObject(with: encoded),
              let data = try? JSONSerialization.data(withJSONObject: ["rules": list]),
              let json = String(data: data, encoding: .utf8) else {
            return
        }
        webView.evaluateJavaScript("window.riseAlertsRestore && window.riseAlertsRestore(\(json));")
    }

    private func presentExport(csv: String) {
        guard let url = RiseStore.exportURL(csv: csv) else {
            let alert = UIAlertController(title: "Export failed", message: "The catch log could not be written. Free up device storage and try again.", preferredStyle: .alert)
            alert.addAction(UIAlertAction(title: "OK", style: .default))
            present(alert, animated: true)
            return
        }
        DispatchQueue.main.async { [weak self] in
            guard let self = self else { return }
            let controller = UIActivityViewController(activityItems: [url], applicationActivities: nil)
            controller.popoverPresentationController?.sourceView = self.view
            controller.popoverPresentationController?.sourceRect = CGRect(
                x: self.view.bounds.midX,
                y: self.view.bounds.midY,
                width: 0,
                height: 0
            )
            controller.popoverPresentationController?.permittedArrowDirections = []
            self.present(controller, animated: true)
        }
    }

    /// Hands the container's copy of the journal back to the web layer, which
    /// restores it if localStorage has been cleared or has fallen behind.
    private func restoreLogIfAvailable() {
        guard let json = RiseStore.loadLog() else { return }
        let payload: [String: Any] = ["body": json]
        guard let data = try? JSONSerialization.data(withJSONObject: payload),
              let encoded = String(data: data, encoding: .utf8) else {
            return
        }
        webView.evaluateJavaScript("window.riseLogRestore && window.riseLogRestore(\(encoded));")
    }

    /// The only hosts the web layer may ask the container to fetch. The bridge
    /// used to relay any http(s) URL the page handed it, which made it a general
    /// purpose proxy sitting inside the app. The rule itself - https, one of
    /// these hosts, the default port, no credentials - is
    /// RiseWatchValidation.isAllowedFetchURL (Foundation-only, so it is
    /// tested), and RiseFetchRedirectGuard applies it to every redirect too.
    private static let allowedFetchHosts: Set<String> = [
        "waterservices.usgs.gov",
        "apps.wrd.state.or.us",
        "api.weather.gov",
        "myodfw.com",
        "www.myodfw.com"
    ]

    private func handleDataFetchMessage(_ message: WKScriptMessage) {
        guard let payload = message.body as? [String: Any],
              let requestId = payload["id"] as? String,
              let urlString = payload["url"] as? String,
              let url = URL(string: urlString),
              RiseWatchValidation.isAllowedFetchURL(url, hosts: Self.allowedFetchHosts) else {
            sendDataFetchResult(
                id: (message.body as? [String: Any])?["id"] as? String ?? "",
                statusCode: 0,
                body: "",
                error: "Blocked data request."
            )
            return
        }

        let redirectGuard = RiseFetchRedirectGuard(allowedHosts: Self.allowedFetchHosts)
        Task {
            do {
                var request = URLRequest(url: url)
                request.timeoutInterval = 12
                request.setValue("The Rise iOS/1.0 (Central Oregon fly-fishing companion)", forHTTPHeaderField: "User-Agent")
                request.setValue("*/*", forHTTPHeaderField: "Accept")

                let (data, response) = try await URLSession.shared.data(for: request, delegate: redirectGuard)
                let statusCode = (response as? HTTPURLResponse)?.statusCode ?? 200
                // Lossy, not optional: a page with one byte that is not UTF-8
                // (a Windows-1252 apostrophe pasted into ODFW's CMS) used to
                // arrive as an empty body reported as a success.
                let body = String(decoding: data, as: UTF8.self)
                let error = (200..<300).contains(statusCode) ? "" : "HTTP \(statusCode)"
                sendDataFetchResult(id: requestId, statusCode: statusCode, body: body, error: error)
            } catch {
                sendDataFetchResult(id: requestId, statusCode: 0, body: "", error: error.localizedDescription)
            }
        }
    }

    private func sendDataFetchResult(id: String, statusCode: Int, body: String, error: String) {
        let payload: [String: Any] = [
            "id": id,
            "ok": error.isEmpty,
            "status": statusCode,
            "body": body,
            "error": error
        ]

        guard let data = try? JSONSerialization.data(withJSONObject: payload),
              let json = String(data: data, encoding: .utf8) else {
            return
        }

        DispatchQueue.main.async { [weak self] in
            self?.webView.evaluateJavaScript("window.riseNativeFetchResult && window.riseNativeFetchResult(\(json));")
        }
    }

    func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
        restoreLogIfAvailable()
        restoreAlertsIfAvailable()
        // After the journal restore, so held Watch catches merge into the
        // restored journal rather than racing it.
        RiseWatchBridge.shared.pageDidFinishLoading(self)
    }

    /// iOS kills the WebContent process under memory pressure - a journal full
    /// of photos while the camera is open is enough. WebKit does not recover on
    /// its own, so without this the app sat on a blank teal screen until it was
    /// force-quit. Reloading restores the page, and didFinish then hands the
    /// container's journal back to it.
    func webViewWebContentProcessDidTerminate(_ webView: WKWebView) {
        loadRiseApp()
    }

    func webView(
        _ webView: WKWebView,
        decidePolicyFor navigationAction: WKNavigationAction,
        decisionHandler: @escaping (WKNavigationActionPolicy) -> Void
    ) {
        guard navigationAction.navigationType == .linkActivated,
              let url = navigationAction.request.url,
              ["http", "https"].contains(url.scheme?.lowercased() ?? "") else {
            decisionHandler(.allow)
            return
        }

        UIApplication.shared.open(url)
        decisionHandler(.cancel)
    }
}

/// The Apple Watch bridge hands held catches to the page through here.
extension RiseViewController: RiseWatchPageHost {
    func runWatchScript(_ script: String) {
        webView.evaluateJavaScript(script)
    }
}
