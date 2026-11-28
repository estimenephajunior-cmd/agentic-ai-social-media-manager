import {TopBar} from "@/components/TopBar";
import {PostWorkspace} from "@/components/PostWorkspace";
import {StudioClient} from "./StudioClient";
export default function StudioPage(){return <div className="space-y-7"><TopBar title="Content Studio"/><nav aria-label="Studio sections" className="flex flex-wrap gap-2"><a className="action" href="#saved">Saved content</a><a className="action" href="#generate">Generate new content</a></nav><div id="saved" className="scroll-mt-24"><PostWorkspace/></div><section id="generate" className="scroll-mt-24 space-y-4"><h2 className="text-lg font-semibold">Create new content</h2><StudioClient/></section></div>}
