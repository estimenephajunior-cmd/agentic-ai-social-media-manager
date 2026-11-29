export const DEFAULT_TIMEZONE="America/New_York";
function parts(date:Date,zone:string){const result:Record<string,string>={};for(const p of new Intl.DateTimeFormat("en-CA",{timeZone:zone,year:"numeric",month:"2-digit",day:"2-digit",hour:"2-digit",minute:"2-digit",hourCycle:"h23"}).formatToParts(date)){result[p.type]=p.value}return result}
function parseUtc(iso: string) {
  return new Date(/(?:Z|[+-]\d{2}:\d{2})$/i.test(iso) ? iso : iso + "Z");
}
export function utcToLocalInput(iso:string,zone:string){const p=parts(parseUtc(iso),zone);return `${p.year}-${p.month}-${p.day}T${p.hour}:${p.minute}`}
export function localInputToUtc(value:string,zone:string):string{
if(!/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}$/.test(value))throw new Error("Choose a valid date and time.");
const raw=Date.parse(value+"Z");if(!Number.isFinite(raw))throw new Error("Invalid date.");
const offsets=new Set<number>();for(let h=-48;h<=48;h+=6){const sample=new Date(raw+h*3600000),p=parts(sample,zone);offsets.add((Date.parse(`${p.year}-${p.month}-${p.day}T${p.hour}:${p.minute}:00Z`)-sample.getTime())/60000)}
const matches=[...offsets].map(offset=>new Date(raw-offset*60000)).filter(date=>utcToLocalInput(date.toISOString(),zone)===value);
if(!matches.length)throw new Error("This local time does not exist because of a daylight-saving change. Choose another time.");
if(matches.length>1)throw new Error("This local time occurs twice because of a daylight-saving change. Choose an unambiguous time.");
return matches[0].toISOString();
}
export function formatWhen(iso:string|null|undefined,zone:string){if(!iso)return "Not scheduled";return new Intl.DateTimeFormat(undefined,{timeZone:zone,dateStyle:"medium",timeStyle:"short"}).format(parseUtc(iso))}

export function dateRange(from: string, through: string, zone: string) {
  if (from && through && from > through) throw new Error("The start date must be before or on the end date.");
  const params: Record<string, string> = {};
  if (from) params.from_iso = localInputToUtc(`${from}T00:00`, zone);
  if (through) {
    const nextDay = new Date(`${through}T00:00Z`);
    nextDay.setUTCDate(nextDay.getUTCDate() + 1);
    params.to_iso = localInputToUtc(`${nextDay.toISOString().slice(0, 10)}T00:00`, zone);
  }
  return params;
}
