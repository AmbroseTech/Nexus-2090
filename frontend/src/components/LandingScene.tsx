import { AgentNetwork } from './AgentNetwork'

/** The same network as in the app, idle, because no mission is running on this page. */
export default function LandingScene() {
  return <AgentNetwork events={[]} />
}
