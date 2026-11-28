import Foundation

enum PilotError: LocalizedError {
    case serverURL, credentials, clipSize, clipFormat, clipDuration, timeout, processing, request

    var errorDescription: String? {
        switch self {
        case .serverURL: return "Enter the HTTPS address of the cloud server."
        case .credentials: return "Check your pilot username and password."
        case .clipSize: return "Choose a video under 25 MB."
        case .clipFormat: return "Choose an MP4 or MOV video."
        case .clipDuration: return "Choose a playable video up to 60 seconds long."
        case .timeout: return "Cloud analysis took too long. Try again with a shorter clip."
        case .processing: return "The cloud couldn’t process this video. Try a different clip."
        case .request: return "The cloud request failed. Check your connection and try again."
        }
    }
}

struct PilotSession: Decodable {
    let sessionId: UUID
    let sessionToken: String
}

struct PoseResult: Decodable {
    let analysisType: String?
    let experimentalFeedback: String?
    let usableFrameFraction: Double?
    let extensionCycleCandidates: Int?
}

private struct JobStatus: Decodable {
    let status: String
    let result: PoseResult?
}

private struct SessionRequest: Encodable {
    let stationId = "demo-station"
    let consent = true
    let leadArm: String
}

private final class NoRedirects: NSObject, URLSessionTaskDelegate {
    func urlSession(
        _ session: URLSession,
        task: URLSessionTask,
        willPerformHTTPRedirection response: HTTPURLResponse,
        newRequest request: URLRequest,
        completionHandler: @escaping (URLRequest?) -> Void
    ) {
        completionHandler(nil)
    }
}

struct PilotClient {
    private let endpoint: URL
    private let authorization: String
    private static let network = URLSession(configuration: .ephemeral, delegate: NoRedirects(), delegateQueue: nil)

    init(server: String, username: String, password: String) throws {
        guard let parts = URLComponents(string: server.trimmingCharacters(in: .whitespacesAndNewlines)),
              parts.scheme?.lowercased() == "https", let host = parts.host, !host.isEmpty,
              parts.user == nil, parts.password == nil, parts.query == nil, parts.fragment == nil,
              parts.path.isEmpty || parts.path == "/", let url = parts.url else {
            throw PilotError.serverURL
        }
        guard !username.isEmpty, !username.contains(":"), !password.isEmpty else { throw PilotError.credentials }
        endpoint = url.appendingPathComponent("api").appendingPathComponent("sessions")
        authorization = "Basic " + Data("\(username):\(password)".utf8).base64EncodedString()
    }

    func createSession(leadArm: String) async throws -> PilotSession {
        var request = makeRequest("POST")
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        let encoder = JSONEncoder()
        encoder.keyEncodingStrategy = .convertToSnakeCase
        request.httpBody = try encoder.encode(SessionRequest(leadArm: leadArm))
        return try decode(PilotSession.self, from: await send(request))
    }

    func upload(_ url: URL, for session: PilotSession) async throws {
        let isMOV = url.pathExtension == "mov"
        let boundary = UUID().uuidString
        let suffix = isMOV ? "mov" : "mp4"
        let type = isMOV ? "video/quicktime" : "video/mp4"
        var request = makeRequest("POST", session: session, upload: true)
        request.setValue("multipart/form-data; boundary=\(boundary)", forHTTPHeaderField: "Content-Type")
        var body = Data("--\(boundary)\r\nContent-Disposition: form-data; name=\"video\"; filename=\"clip.\(suffix)\"\r\nContent-Type: \(type)\r\n\r\n".utf8)
        let video = try Data(contentsOf: url, options: .mappedIfSafe)
        guard !video.isEmpty, video.count <= SelectedVideo.maxBytes else { throw PilotError.clipSize }
        body.append(video)
        body.append(Data("\r\n--\(boundary)--\r\n".utf8))
        request.httpBody = body
        _ = try await send(request)
    }

    func waitForResult(for session: PilotSession) async throws -> PoseResult {
        let clock = ContinuousClock()
        let deadline = clock.now.advanced(by: .seconds(120))
        while clock.now < deadline {
            let job = try decode(JobStatus.self, from: await send(makeRequest("GET", session: session)))
            if job.status == "failed" { throw PilotError.processing }
            if job.status == "completed" {
                guard let result = job.result, result.analysisType == "experimental_pose_extension_v1" else {
                    throw PilotError.processing
                }
                return result
            }
            try await Task.sleep(for: .seconds(2))
        }
        throw PilotError.timeout
    }

    func delete(_ session: PilotSession) async throws {
        _ = try await send(makeRequest("DELETE", session: session))
    }

    private func makeRequest(_ method: String, session: PilotSession? = nil, upload: Bool = false) -> URLRequest {
        var url = endpoint
        if let session { url.appendPathComponent(session.sessionId.uuidString.lowercased()) }
        if upload { url.appendPathComponent("video") }
        var request = URLRequest(url: url, timeoutInterval: 60)
        request.httpMethod = method
        request.setValue(authorization, forHTTPHeaderField: "Authorization")
        if let session { request.setValue(session.sessionToken, forHTTPHeaderField: "X-Session-Token") }
        return request
    }

    private func send(_ request: URLRequest) async throws -> Data {
        let (data, response) = try await Self.network.data(for: request)
        guard let response = response as? HTTPURLResponse else { throw PilotError.request }
        switch response.statusCode {
        case 200..<300: return data
        case 401, 403: throw PilotError.credentials
        case 413: throw PilotError.clipSize
        case 415: throw PilotError.clipFormat
        default: throw PilotError.request
        }
    }

    private func decode<T: Decodable>(_ type: T.Type, from data: Data) throws -> T {
        let decoder = JSONDecoder()
        decoder.keyDecodingStrategy = .convertFromSnakeCase
        return try decoder.decode(type, from: data)
    }
}
