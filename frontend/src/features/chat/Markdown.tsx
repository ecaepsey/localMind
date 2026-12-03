import ReactMarkdown from 'react-markdown'
import rehypeHighlight from 'rehype-highlight'
import remarkGfm from 'remark-gfm'
import 'highlight.js/styles/github-dark.css'
import { CITE_PREFIX, linkCitations } from './citations'

interface Props {
  content: string
  // Called with a source id ("S1") when a citation number is clicked.
  onCite?: (sourceId: string) => void
}

// Raw HTML in model output is never rendered (react-markdown escapes it without rehype-raw).
export function Markdown({ content, onCite }: Props) {
  return (
    <div className="prose prose-slate max-w-none dark:prose-invert prose-pre:bg-[#0d1117] prose-pre:p-0 prose-code:before:content-none prose-code:after:content-none">
      <ReactMarkdown
        remarkPlugins={[remarkGfm]}
        rehypePlugins={[rehypeHighlight]}
        components={{
          a: ({ href, children }) => {
            if (onCite && href?.startsWith(CITE_PREFIX)) {
              const sourceId = href.slice(CITE_PREFIX.length)
              return (
                <button
                  type="button"
                  onClick={() => onCite(sourceId)}
                  className="mx-0.5 rounded bg-indigo-50 px-1 align-super text-[0.7em] font-semibold text-indigo-700 no-underline hover:bg-indigo-100 dark:bg-indigo-950 dark:text-indigo-300"
                >
                  {children}
                </button>
              )
            }
            return (
              <a href={href} target="_blank" rel="noreferrer noopener">
                {children}
              </a>
            )
          },
        }}
      >
        {onCite ? linkCitations(content) : content}
      </ReactMarkdown>
    </div>
  )
}
