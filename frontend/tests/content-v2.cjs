// Node 22.13+ can remove TypeScript annotations without a compiler API dependency.
const fs=require('fs'),{stripTypeScriptTypes}=require('node:module'),assert=require('assert'),path=require('path');
const source=fs.readFileSync(path.join(__dirname,'../../client/speech-content.ts'),'utf8');
const code=stripTypeScriptTypes(source).replace(/^export function (\w+)\(/gm,'exports.$1 = function $1(');
const target={};new Function('exports',code)(target);
const cases=[['Hola.','Hola.'],['Hola. ```secret code``` Adiós.','Hola. Adiós.'],['<tool>tool body</tool> Bien.','Bien.'],['tool_result: data\nBien.','Bien.'],['Mira https://example.com/secret Bien.','Mira Bien.'],['api_key=fixture-secret Bien.','[dato sensible omitido] Bien.'],['Bearer fixture-value Bien.','[dato sensible omitido] Bien.'],['-----BEGIN PRIVATE KEY-----\nfixture\n-----END PRIVATE KEY----- Bien.','Bien.'],['[Etiqueta](https://example.com) `code`','Etiqueta'],['No cambies 149,95 euros.','No cambies 149,95 euros.']];
for(const [input,expected] of cases)assert.strictEqual(target.speakableText(input),expected);
const original='No cambies 149,95 euros.\nSegunda línea.';
assert.strictEqual(target.faithfulSpeechText(original),original);
assert.throws(()=>target.faithfulSpeechText('api_key=fixture-secret'),/credenciales/);
console.log((cases.length+2)+' content filter checks PASS');
