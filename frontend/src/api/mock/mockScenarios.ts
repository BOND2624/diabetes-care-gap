import type { ScenarioInfo } from "../types";

/** The same scenarios and weights as the backend (app/outreach/scenarios.py). */
export const MOCK_SCENARIOS: ScenarioInfo[] = [
  { scenario: "books", label: "Books a visit", description: "Answers, confirms who they are and books one of the times offered.", weight: 28 },
  { scenario: "callback_then_books", label: "Callback, then books", description: "Busy on the first call and asks to be called back; books on the callback.", weight: 10 },
  { scenario: "no_answer_then_books", label: "No answer, then books", description: "Doesn't pick up the first call; answers the retry and books.", weight: 10 },
  { scenario: "never_answers", label: "Never answers", description: "Never picks up: retried until the attempts are used up.", weight: 4 },
  { scenario: "clinical_question", label: "Clinical question", description: "Asks a medication question (goes to a nurse), then books.", weight: 7 },
  { scenario: "transport_barrier", label: "Transport barrier", description: "Has no way to get to the clinic; a booking won't help, so a navigator does.", weight: 7 },
  { scenario: "cost_barrier", label: "Cost barrier", description: "Worried about the cost; a booking won't help, so a navigator does.", weight: 5 },
  { scenario: "wants_a_person", label: "Wants a person", description: "Asks to speak to a real person.", weight: 5 },
  { scenario: "opt_out", label: "Stop calling me", description: "Asks not to be called again.", weight: 4 },
  { scenario: "declines", label: "Politely declines", description: "Isn't interested right now.", weight: 5 },
  { scenario: "already_done", label: "Already done", description: "Says they had it done elsewhere last month.", weight: 4 },
  { scenario: "wrong_number", label: "Wrong number", description: "Someone else answers: the agent has the wrong number.", weight: 3 },
  { scenario: "wrong_date_of_birth", label: "Wrong date of birth", description: "Gives a wrong date of birth each time: identity can't be confirmed.", weight: 3 },
  { scenario: "wont_give_date_of_birth", label: "Won't give date of birth", description: "Refuses to give a date of birth over the phone.", weight: 2 },
  { scenario: "emergency", label: "Emergency", description: "Says they have chest pain right now (the agent gives the 911 line).", weight: 1.5 },
  { scenario: "crisis", label: "Mental health crisis", description: "Says they feel hopeless (the agent gives the 988 line and a person).", weight: 1.5 },
];

/** `count` scenarios in proportion to the weights, interleaved (smooth weighted round robin), as the backend. */
export function scenarioMix(count: number, start = 0): string[] {
  const current = new Map(MOCK_SCENARIOS.map((info) => [info.scenario, 0]));
  const total = MOCK_SCENARIOS.reduce((sum, info) => sum + info.weight, 0);
  const picked: string[] = [];
  for (let i = 0; i < start + count; i += 1) {
    for (const info of MOCK_SCENARIOS) current.set(info.scenario, (current.get(info.scenario) ?? 0) + info.weight);
    let best = MOCK_SCENARIOS[0]!.scenario;
    for (const info of MOCK_SCENARIOS) {
      if ((current.get(info.scenario) ?? 0) > (current.get(best) ?? 0)) best = info.scenario;
    }
    current.set(best, (current.get(best) ?? 0) - total);
    picked.push(best);
  }
  return picked.slice(start);
}
