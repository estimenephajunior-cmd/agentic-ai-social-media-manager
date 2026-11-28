"use client";
import Image from "next/image";
import {apiBaseUrl} from "@/lib/api";
export function MediaPreview({urls,caption}:{urls:(string|null|undefined)[];caption?:string}){
const images=[...new Set(urls.filter((url):url is string=>Boolean(url)))];
return images.length?<div className="grid grid-cols-1 gap-3 sm:grid-cols-2">{images.map((url,i)=><figure key={url} className="min-w-0 overflow-hidden rounded-xl border border-white/10 bg-black/20"><Image src={url.startsWith("/")?apiBaseUrl()+url:url} width={1080} height={1080} unoptimized className="h-auto max-h-80 w-full object-contain" alt={`${caption||"Post preview"}${images.length>1?` — slide ${i+1} of ${images.length}`:""}`}/>{images.length>1?<figcaption className="p-2 text-xs text-white/60">Slide {i+1} of {images.length}</figcaption>:null}</figure>)}</div>:null;
}
