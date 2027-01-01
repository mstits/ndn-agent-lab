// Observe tool selection from live MCP descriptions. No credentials or write access.
import Foundation
import FoundationModels

@Generable
struct Choice {
    @Guide(description: "Exact advertised tool name, or none when the task needs no external information.")
    var tool: String
    @Guide(description: "For a lookup, one short search phrase from the question. Otherwise use an empty string.")
    var query: String
}

@main
struct SelectTool {
    static func main() async throws {
        guard SystemLanguageModel.default.availability == .available,
              let catalog = readLine() else { throw Failure.unavailable }
        while let task = readLine() {
            let session = LanguageModelSession(instructions: """
            Select a tool for the user's request from these available tools.
            Choose none when the question can be answered without a tool.
            Use only the tool names and descriptions below. Do not perform the task.
            \(catalog)
            """)
            let result = try await session.respond(to: task, generating: Choice.self,
                options: GenerationOptions(samplingMode: .greedy))
            let row = ["tool": result.content.tool, "query": result.content.query]
            let data = try JSONSerialization.data(withJSONObject: row)
            print(String(decoding: data, as: UTF8.self))
        }
    }
    enum Failure: Error { case unavailable }
}
