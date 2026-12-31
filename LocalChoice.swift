// Optional local decision engine for the two demo agents. No tools or network access.
import Foundation
import FoundationModels

@Generable
enum FollowUp: String {
    case monitor
    case repeatMeasurement
    case inspectSlowPath
}

@main
struct LocalChoice {
    static func main() async throws {
        let args = CommandLine.arguments
        guard SystemLanguageModel.default.availability == .available else {
            throw Failure.modelUnavailable
        }
        guard args.count == 3 || args.count == 4 else { throw Failure.invalidInput }
        let values = args[2].split(separator: ",").compactMap { Int($0) }
        guard values.count == 3, values.allSatisfy({ (0...60000).contains($0) }) else {
            throw Failure.invalidInput
        }
        let task: String
        if args[1] == "analyst", args.count == 3 {
            task = "As the network analyst, recommend a follow-up."
        } else if args[1] == "reviewer", args.count == 4, let proposed = FollowUp(rawValue: args[3]) {
            task = "As an independent reviewer, decide the follow-up. You can revise the analyst's suggestion of \(proposed.rawValue)."
        } else {
            throw Failure.invalidInput
        }
        let session = LanguageModelSession(instructions: """
        You review synthetic latency measurements. The objective is 100 ms or less.
        Monitor a stable baseline. Prefer another measurement for an isolated spike.
        Inspect a slow path for a persistent or severe breach.
        """)
        let result = try await session.respond(
            to: "\(task) Ordered measurements in milliseconds are \(values).",
            generating: FollowUp.self, options: GenerationOptions(samplingMode: .greedy))
        print(result.content.rawValue)
    }

    enum Failure: Error { case invalidInput, modelUnavailable }
}
