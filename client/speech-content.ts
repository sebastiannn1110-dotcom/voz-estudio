export function speakableText(text:string):string {
 return text.replace(/-----BEGIN [^-]*PRIVATE KEY-----[\s\S]*?(?:-----END [^-]*PRIVATE KEY-----|$)/gi,' ')
 .replace(/```[\s\S]*?(?:```|$)|~~~[\s\S]*?(?:~~~|$)/g,' ')
 .replace(/<(tool|function|script|style)\b[^>]*>[\s\S]*?<\/\1\s*>/gi,' ')
 .replace(/^\s*(tool_call|tool_result|function_call|function_result)\s*[:=].*$/gim,' ')
 .replace(/`[^`\n]*`/g,' ').replace(/!\[[^\]]*\]\([^)]*\)/g,' ')
 .replace(/\[([^\]]+)\]\([^)]*\)/g,'$1').replace(/https?:\/\/[^\s<>]+/gi,' ')
 .replace(/\bBearer\s+[A-Za-z0-9._~+\/-]+=*/gi,'[dato sensible omitido]')
 .replace(/\b(sk-[A-Za-z0-9_-]{12,}|AKIA[A-Z0-9]{16}|gh[pousr]_[A-Za-z0-9]{20,})\b/g,'[dato sensible omitido]')
 .replace(/\beyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\b/g,'[dato sensible omitido]')
 .replace(/\b(api[_ -]?key|access[_ -]?token|secret|password|contraseña)\s*[:=]\s*("[^"]*"|'[^']*'|[^\s,;]+)/gi,'[dato sensible omitido]')
 .replace(/<[^>]*>/g,' ').replace(/^\s{0,3}(#{1,6}\s*|>\s*|[-*+]\s+|\d+[.)]\s+)/gm,'')
 .replace(/[*_]{1,3}/g,'').replace(/\s+/g,' ').trim();
}

/** Preserve all user-visible content; fail explicitly instead of silently redacting. */
export function faithfulSpeechText(text:string):string {
 if(typeof text!=='string'||!text.trim()||text.length>5000)throw Error('La lectura admite de 1 a 5000 caracteres.');
 const sensitive=/-----BEGIN [^-]*PRIVATE KEY-----|\bBearer\s+\S+|\b(?:sk-[A-Za-z0-9_-]{12,}|AKIA[A-Z0-9]{16}|gh[pousr]_[A-Za-z0-9]{20,})\b|\beyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\b|\b(?:api[_ -]?key|access[_ -]?token|secret|password|contraseña)\s*[:=]/i;
 if(sensitive.test(text))throw Error('El texto contiene posibles credenciales. Quite ese fragmento explícitamente antes de leer; no se omitió contenido ni se generó audio.');
 return text;
}
