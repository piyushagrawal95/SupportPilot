import ReactMarkdown from "react-markdown"
import remarkGfm from "remark-gfm"

//Note ka markdown ka headings, bullets, bold, table 
export default function MarkdownView({children}){
    return(
        <div className="md-preview">
            <ReactMarkdown remarkPlugins={[remarkGfm]}>
                {children?.trim()?children:"*Nothing to preview yet.*"}
            </ReactMarkdown>
        </div>
    )
}