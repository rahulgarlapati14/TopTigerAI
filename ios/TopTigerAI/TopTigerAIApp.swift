import AVFoundation
import CoreTransferable
import PhotosUI
import SwiftUI
import UniformTypeIdentifiers

@main
struct TopTigerAIApp: App {
    var body: some Scene {
        WindowGroup { AnalysisView() }
    }
}

struct SelectedVideo: Transferable {
    static let maxBytes = 25 * 1024 * 1024
    let url: URL

    static var transferRepresentation: some TransferRepresentation {
        FileRepresentation(importedContentType: .movie) { file in
            let size = try file.file.resourceValues(forKeys: [.fileSizeKey]).fileSize
            guard let size, size > 0, size <= maxBytes else { throw PilotError.clipSize }
            let ext = file.file.pathExtension.lowercased()
            guard ext == "mp4" || ext == "mov" else { throw PilotError.clipFormat }
            let destination = FileManager.default.temporaryDirectory
                .appendingPathComponent(UUID().uuidString).appendingPathExtension(ext)
            try FileManager.default.copyItem(at: file.file, to: destination)
            return SelectedVideo(url: destination)
        }
    }
}

struct AnalysisView: View {
    @AppStorage("pilotServer") private var server = ""
    @AppStorage("pilotUsername") private var username = ""
    @State private var password = ""
    @State private var selection: PhotosPickerItem?
    @State private var leadArm = "left"
    @State private var consent = false
    @State private var busy = false
    @State private var status = ""
    @State private var result: PoseResult?

    var body: some View {
        NavigationStack {
            Form {
                Section {
                    Text("Choose a solo training clip to get a filming suggestion.")
                    Picker("Lead arm", selection: $leadArm) {
                        Text("Left").tag("left")
                        Text("Right").tag("right")
                    }
                    .pickerStyle(.segmented)
                    Toggle(isOn: $consent) {
                        Text("I’m 18 or older and consent to uploading this clip for analysis.")
                    }
                    PhotosPicker(selection: $selection, matching: .videos, preferredItemEncoding: .current) {
                        Label("Choose video", systemImage: "video")
                    }
                    .disabled(!consent || server.isEmpty || username.isEmpty || password.isEmpty)
                } header: {
                    Text("Video")
                } footer: {
                    Text("Choose a clip up to 60 seconds and 25 MB. Keep other people out of frame.")
                }
                .disabled(busy)

                if busy || !status.isEmpty {
                    Section {
                        if busy { ProgressView(status) }
                        else { Text(status) }
                    }
                }

                if let result {
                    Section {
                        Text(result.experimentalFeedback ?? "The cloud couldn’t prepare a suggestion. Try again later.")
                        if let visibility = result.usableFrameFraction {
                            Text("Usable pose frames: \(visibility.formatted(.percent.precision(.fractionLength(0))))")
                                .foregroundStyle(.secondary)
                            if result.extensionCycleCandidates == nil {
                                Text("Visibility was too low to estimate movement cycles.")
                                    .foregroundStyle(.secondary)
                            }
                        }
                    } header: {
                        Text("Filming suggestion")
                    } footer: {
                        Text("Experimental feedback for recording. Technique assessment requires coach review.")
                    }
                }

                Section("Cloud connection") {
                    TextField("HTTPS server URL", text: $server)
                        .keyboardType(.URL)
                        .textContentType(.URL)
                        .textInputAutocapitalization(.never)
                        .autocorrectionDisabled()
                    TextField("Pilot username", text: $username)
                        .textContentType(.username)
                        .textInputAutocapitalization(.never)
                        .autocorrectionDisabled()
                    SecureField("Pilot password", text: $password)
                        .textContentType(.password)
                }
                .disabled(busy)
            }
            .navigationTitle("TopTigerAI")
            .onChange(of: selection) { _, item in
                guard let item else { return }
                busy = true
                result = nil
                status = "Preparing video…"
                Task { await analyze(item) }
            }
        }
    }

    @MainActor
    private func analyze(_ item: PhotosPickerItem) async {
        defer {
            selection = nil
            busy = false
        }
        do {
            let client = try PilotClient(server: server, username: username, password: password)
            guard let clip = try await item.loadTransferable(type: SelectedVideo.self) else {
                throw PilotError.clipFormat
            }
            defer { try? FileManager.default.removeItem(at: clip.url) }

            let duration = (try await AVURLAsset(url: clip.url).load(.duration)).seconds
            guard duration.isFinite, duration > 0, duration <= 60 else { throw PilotError.clipDuration }
            status = "Uploading video…"
            let session = try await client.createSession(leadArm: leadArm)
            do {
                try await client.upload(clip.url, for: session)
                status = "Analyzing video in the cloud…"
                result = try await client.waitForResult(for: session)
                status = ""
            } catch {
                status = error.localizedDescription
            }
            do {
                try await client.delete(session)
            } catch {
                let notice = "Couldn’t confirm deletion of the cloud upload."
                status = status.isEmpty ? notice : "\(status) \(notice)"
            }
        } catch {
            status = error.localizedDescription
        }
    }
}
