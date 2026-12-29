import Markdown from 'react-markdown'
import remarkGfm from 'remark-gfm'

import type { SourceDoc } from '../lib/api'

/** Renders agent-written Markdown. Raw HTML stays inert, and [S1] style citations link to the retrieved source. */
export function Report({ text, sources = [] }: { text: string; sources?: SourceDoc[] }) {
  const by = new Map(sources.map((s) => [s.ref, s]))
  const linked = text.replace(/\bS\d{1,3}\b(?!\]\(|:)/g, (ref) => (by.has(ref) ? `[${ref}](${encodeURI(by.get(ref)!.url)})` : ref))
  return (
    <div className="prose max-w-[75ch]">
      <Markdown
        remarkPlugins={[remarkGfm]}
        components={{
          a: ({ href, children }) => <a href={href} target="_blank" rel="noopener noreferrer nofollow">{children}</a>,
          img: ({ alt }) => <span>{alt}</span>,
        }}
      >
        {linked}
      </Markdown>
    </div>
  )
}
