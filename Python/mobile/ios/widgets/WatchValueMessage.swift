// Copyright (c) 2026 Marc-Andre Voyer (marcandre.voyer@gmail.com)
// SPDX-License-Identifier: MIT

import Foundation

/// Watch Connectivity envelope for the existing JSON snapshot and refresh request.
struct WatchValueMessage {
    private enum Key {
        static let values = "values"
        static let queuedPublication = "logisticsValues"
        static let request = "requestValues"
    }

    let snapshotData: Data

    init(snapshot: WatchValueSnapshot) throws {
        let encoder = JSONEncoder()
        // Application-context deduplication compares the encoded bytes.
        encoder.outputFormatting = .sortedKeys
        snapshotData = try encoder.encode(snapshot)
    }

    init?(payload: [String: Any]) {
        guard let data = payload[Key.values] as? Data else { return nil }
        snapshotData = data
    }

    var payload: [String: Any] { [Key.values: snapshotData] }
    var queuedPayload: [String: Any] { [Key.values: snapshotData, Key.queuedPublication: true] }
    static var refreshRequest: [String: Any] { [Key.request: true] }

    static func isQueuedPublication(_ payload: [String: Any]) -> Bool {
        payload[Key.queuedPublication] as? Bool == true
    }
}
