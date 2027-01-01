const e=globalThis,t=e.ShadowRoot&&(void 0===e.ShadyCSS||e.ShadyCSS.nativeShadow)&&"adoptedStyleSheets"in Document.prototype&&"replace"in CSSStyleSheet.prototype,i=Symbol(),r=new WeakMap;let a=class{constructor(e,t,r){if(this._$cssResult$=!0,r!==i)throw Error("CSSResult is not constructable. Use `unsafeCSS` or `css` instead.");this.cssText=e,this.t=t}get styleSheet(){let e=this.o;const i=this.t;if(t&&void 0===e){const t=void 0!==i&&1===i.length;t&&(e=r.get(i)),void 0===e&&((this.o=e=new CSSStyleSheet).replaceSync(this.cssText),t&&r.set(i,e))}return e}toString(){return this.cssText}};const s=(e,...t)=>{const r=1===e.length?e[0]:t.reduce((t,i,r)=>t+(e=>{if(!0===e._$cssResult$)return e.cssText;if("number"==typeof e)return e;throw Error("Value passed to 'css' function must be a 'css' function result: "+e+". Use 'unsafeCSS' to pass non-literal values, but take care to ensure page security.")})(i)+e[r+1],e[0]);return new a(r,e,i)},n=t?e=>e:e=>e instanceof CSSStyleSheet?(e=>{let t="";for(const i of e.cssRules)t+=i.cssText;return(e=>new a("string"==typeof e?e:e+"",void 0,i))(t)})(e):e,{is:o,defineProperty:l,getOwnPropertyDescriptor:c,getOwnPropertyNames:d,getOwnPropertySymbols:h,getPrototypeOf:p}=Object,u=globalThis,g=u.trustedTypes,m=g?g.emptyScript:"",v=u.reactiveElementPolyfillSupport,f=(e,t)=>e,_={toAttribute(e,t){switch(t){case Boolean:e=e?m:null;break;case Object:case Array:e=null==e?e:JSON.stringify(e)}return e},fromAttribute(e,t){let i=e;switch(t){case Boolean:i=null!==e;break;case Number:i=null===e?null:Number(e);break;case Object:case Array:try{i=JSON.parse(e)}catch(e){i=null}}return i}},b=(e,t)=>!o(e,t),x={attribute:!0,type:String,converter:_,reflect:!1,useDefault:!1,hasChanged:b};Symbol.metadata??=Symbol("metadata"),u.litPropertyMetadata??=new WeakMap;let y=class extends HTMLElement{static addInitializer(e){this._$Ei(),(this.l??=[]).push(e)}static get observedAttributes(){return this.finalize(),this._$Eh&&[...this._$Eh.keys()]}static createProperty(e,t=x){if(t.state&&(t.attribute=!1),this._$Ei(),this.prototype.hasOwnProperty(e)&&((t=Object.create(t)).wrapped=!0),this.elementProperties.set(e,t),!t.noAccessor){const i=Symbol(),r=this.getPropertyDescriptor(e,i,t);void 0!==r&&l(this.prototype,e,r)}}static getPropertyDescriptor(e,t,i){const{get:r,set:a}=c(this.prototype,e)??{get(){return this[t]},set(e){this[t]=e}};return{get:r,set(t){const s=r?.call(this);a?.call(this,t),this.requestUpdate(e,s,i)},configurable:!0,enumerable:!0}}static getPropertyOptions(e){return this.elementProperties.get(e)??x}static _$Ei(){if(this.hasOwnProperty(f("elementProperties")))return;const e=p(this);e.finalize(),void 0!==e.l&&(this.l=[...e.l]),this.elementProperties=new Map(e.elementProperties)}static finalize(){if(this.hasOwnProperty(f("finalized")))return;if(this.finalized=!0,this._$Ei(),this.hasOwnProperty(f("properties"))){const e=this.properties,t=[...d(e),...h(e)];for(const i of t)this.createProperty(i,e[i])}const e=this[Symbol.metadata];if(null!==e){const t=litPropertyMetadata.get(e);if(void 0!==t)for(const[e,i]of t)this.elementProperties.set(e,i)}this._$Eh=new Map;for(const[e,t]of this.elementProperties){const i=this._$Eu(e,t);void 0!==i&&this._$Eh.set(i,e)}this.elementStyles=this.finalizeStyles(this.styles)}static finalizeStyles(e){const t=[];if(Array.isArray(e)){const i=new Set(e.flat(1/0).reverse());for(const e of i)t.unshift(n(e))}else void 0!==e&&t.push(n(e));return t}static _$Eu(e,t){const i=t.attribute;return!1===i?void 0:"string"==typeof i?i:"string"==typeof e?e.toLowerCase():void 0}constructor(){super(),this._$Ep=void 0,this.isUpdatePending=!1,this.hasUpdated=!1,this._$Em=null,this._$Ev()}_$Ev(){this._$ES=new Promise(e=>this.enableUpdating=e),this._$AL=new Map,this._$E_(),this.requestUpdate(),this.constructor.l?.forEach(e=>e(this))}addController(e){(this._$EO??=new Set).add(e),void 0!==this.renderRoot&&this.isConnected&&e.hostConnected?.()}removeController(e){this._$EO?.delete(e)}_$E_(){const e=new Map,t=this.constructor.elementProperties;for(const i of t.keys())this.hasOwnProperty(i)&&(e.set(i,this[i]),delete this[i]);e.size>0&&(this._$Ep=e)}createRenderRoot(){const i=this.shadowRoot??this.attachShadow(this.constructor.shadowRootOptions);return((i,r)=>{if(t)i.adoptedStyleSheets=r.map(e=>e instanceof CSSStyleSheet?e:e.styleSheet);else for(const t of r){const r=document.createElement("style"),a=e.litNonce;void 0!==a&&r.setAttribute("nonce",a),r.textContent=t.cssText,i.appendChild(r)}})(i,this.constructor.elementStyles),i}connectedCallback(){this.renderRoot??=this.createRenderRoot(),this.enableUpdating(!0),this._$EO?.forEach(e=>e.hostConnected?.())}enableUpdating(e){}disconnectedCallback(){this._$EO?.forEach(e=>e.hostDisconnected?.())}attributeChangedCallback(e,t,i){this._$AK(e,i)}_$ET(e,t){const i=this.constructor.elementProperties.get(e),r=this.constructor._$Eu(e,i);if(void 0!==r&&!0===i.reflect){const a=(void 0!==i.converter?.toAttribute?i.converter:_).toAttribute(t,i.type);this._$Em=e,null==a?this.removeAttribute(r):this.setAttribute(r,a),this._$Em=null}}_$AK(e,t){const i=this.constructor,r=i._$Eh.get(e);if(void 0!==r&&this._$Em!==r){const e=i.getPropertyOptions(r),a="function"==typeof e.converter?{fromAttribute:e.converter}:void 0!==e.converter?.fromAttribute?e.converter:_;this._$Em=r;const s=a.fromAttribute(t,e.type);this[r]=s??this._$Ej?.get(r)??s,this._$Em=null}}requestUpdate(e,t,i,r=!1,a){if(void 0!==e){const s=this.constructor;if(!1===r&&(a=this[e]),i??=s.getPropertyOptions(e),!((i.hasChanged??b)(a,t)||i.useDefault&&i.reflect&&a===this._$Ej?.get(e)&&!this.hasAttribute(s._$Eu(e,i))))return;this.C(e,t,i)}!1===this.isUpdatePending&&(this._$ES=this._$EP())}C(e,t,{useDefault:i,reflect:r,wrapped:a},s){i&&!(this._$Ej??=new Map).has(e)&&(this._$Ej.set(e,s??t??this[e]),!0!==a||void 0!==s)||(this._$AL.has(e)||(this.hasUpdated||i||(t=void 0),this._$AL.set(e,t)),!0===r&&this._$Em!==e&&(this._$Eq??=new Set).add(e))}async _$EP(){this.isUpdatePending=!0;try{await this._$ES}catch(e){Promise.reject(e)}const e=this.scheduleUpdate();return null!=e&&await e,!this.isUpdatePending}scheduleUpdate(){return this.performUpdate()}performUpdate(){if(!this.isUpdatePending)return;if(!this.hasUpdated){if(this.renderRoot??=this.createRenderRoot(),this._$Ep){for(const[e,t]of this._$Ep)this[e]=t;this._$Ep=void 0}const e=this.constructor.elementProperties;if(e.size>0)for(const[t,i]of e){const{wrapped:e}=i,r=this[t];!0!==e||this._$AL.has(t)||void 0===r||this.C(t,void 0,i,r)}}let e=!1;const t=this._$AL;try{e=this.shouldUpdate(t),e?(this.willUpdate(t),this._$EO?.forEach(e=>e.hostUpdate?.()),this.update(t)):this._$EM()}catch(t){throw e=!1,this._$EM(),t}e&&this._$AE(t)}willUpdate(e){}_$AE(e){this._$EO?.forEach(e=>e.hostUpdated?.()),this.hasUpdated||(this.hasUpdated=!0,this.firstUpdated(e)),this.updated(e)}_$EM(){this._$AL=new Map,this.isUpdatePending=!1}get updateComplete(){return this.getUpdateComplete()}getUpdateComplete(){return this._$ES}shouldUpdate(e){return!0}update(e){this._$Eq&&=this._$Eq.forEach(e=>this._$ET(e,this[e])),this._$EM()}updated(e){}firstUpdated(e){}};y.elementStyles=[],y.shadowRootOptions={mode:"open"},y[f("elementProperties")]=new Map,y[f("finalized")]=new Map,v?.({ReactiveElement:y}),(u.reactiveElementVersions??=[]).push("2.1.2");const w=globalThis,$=e=>e,k=w.trustedTypes,S=k?k.createPolicy("lit-html",{createHTML:e=>e}):void 0,C="$lit$",P=`lit$${Math.random().toFixed(9).slice(2)}$`,A="?"+P,M=`<${A}>`,T=document,D=()=>T.createComment(""),E=e=>null===e||"object"!=typeof e&&"function"!=typeof e,R=Array.isArray,F="[ \t\n\f\r]",O=/<(?:(!--|\/[^a-zA-Z])|(\/?[a-zA-Z][^>\s]*)|(\/?$))/g,W=/-->/g,H=/>/g,N=RegExp(`>|${F}(?:([^\\s"'>=/]+)(${F}*=${F}*(?:[^ \t\n\f\r"'\`<>=]|("|')|))|$)`,"g"),I=/'/g,U=/"/g,q=/^(?:script|style|textarea|title)$/i,B=e=>(t,...i)=>({_$litType$:e,strings:t,values:i}),z=B(1),L=B(2),G=Symbol.for("lit-noChange"),j=Symbol.for("lit-nothing"),V=new WeakMap,X=T.createTreeWalker(T,129);function Y(e,t){if(!R(e)||!e.hasOwnProperty("raw"))throw Error("invalid template strings array");return void 0!==S?S.createHTML(t):t}const K=(e,t)=>{const i=e.length-1,r=[];let a,s=2===t?"<svg>":3===t?"<math>":"",n=O;for(let t=0;t<i;t++){const i=e[t];let o,l,c=-1,d=0;for(;d<i.length&&(n.lastIndex=d,l=n.exec(i),null!==l);)d=n.lastIndex,n===O?"!--"===l[1]?n=W:void 0!==l[1]?n=H:void 0!==l[2]?(q.test(l[2])&&(a=RegExp("</"+l[2],"g")),n=N):void 0!==l[3]&&(n=N):n===N?">"===l[0]?(n=a??O,c=-1):void 0===l[1]?c=-2:(c=n.lastIndex-l[2].length,o=l[1],n=void 0===l[3]?N:'"'===l[3]?U:I):n===U||n===I?n=N:n===W||n===H?n=O:(n=N,a=void 0);const h=n===N&&e[t+1].startsWith("/>")?" ":"";s+=n===O?i+M:c>=0?(r.push(o),i.slice(0,c)+C+i.slice(c)+P+h):i+P+(-2===c?t:h)}return[Y(e,s+(e[i]||"<?>")+(2===t?"</svg>":3===t?"</math>":"")),r]};class Z{constructor({strings:e,_$litType$:t},i){let r;this.parts=[];let a=0,s=0;const n=e.length-1,o=this.parts,[l,c]=K(e,t);if(this.el=Z.createElement(l,i),X.currentNode=this.el.content,2===t||3===t){const e=this.el.content.firstChild;e.replaceWith(...e.childNodes)}for(;null!==(r=X.nextNode())&&o.length<n;){if(1===r.nodeType){if(r.hasAttributes())for(const e of r.getAttributeNames())if(e.endsWith(C)){const t=c[s++],i=r.getAttribute(e).split(P),n=/([.?@])?(.*)/.exec(t);o.push({type:1,index:a,name:n[2],strings:i,ctor:"."===n[1]?ie:"?"===n[1]?re:"@"===n[1]?ae:te}),r.removeAttribute(e)}else e.startsWith(P)&&(o.push({type:6,index:a}),r.removeAttribute(e));if(q.test(r.tagName)){const e=r.textContent.split(P),t=e.length-1;if(t>0){r.textContent=k?k.emptyScript:"";for(let i=0;i<t;i++)r.append(e[i],D()),X.nextNode(),o.push({type:2,index:++a});r.append(e[t],D())}}}else if(8===r.nodeType)if(r.data===A)o.push({type:2,index:a});else{let e=-1;for(;-1!==(e=r.data.indexOf(P,e+1));)o.push({type:7,index:a}),e+=P.length-1}a++}}static createElement(e,t){const i=T.createElement("template");return i.innerHTML=e,i}}function J(e,t,i=e,r){if(t===G)return t;let a=void 0!==r?i._$Co?.[r]:i._$Cl;const s=E(t)?void 0:t._$litDirective$;return a?.constructor!==s&&(a?._$AO?.(!1),void 0===s?a=void 0:(a=new s(e),a._$AT(e,i,r)),void 0!==r?(i._$Co??=[])[r]=a:i._$Cl=a),void 0!==a&&(t=J(e,a._$AS(e,t.values),a,r)),t}class Q{constructor(e,t){this._$AV=[],this._$AN=void 0,this._$AD=e,this._$AM=t}get parentNode(){return this._$AM.parentNode}get _$AU(){return this._$AM._$AU}u(e){const{el:{content:t},parts:i}=this._$AD,r=(e?.creationScope??T).importNode(t,!0);X.currentNode=r;let a=X.nextNode(),s=0,n=0,o=i[0];for(;void 0!==o;){if(s===o.index){let t;2===o.type?t=new ee(a,a.nextSibling,this,e):1===o.type?t=new o.ctor(a,o.name,o.strings,this,e):6===o.type&&(t=new se(a,this,e)),this._$AV.push(t),o=i[++n]}s!==o?.index&&(a=X.nextNode(),s++)}return X.currentNode=T,r}p(e){let t=0;for(const i of this._$AV)void 0!==i&&(void 0!==i.strings?(i._$AI(e,i,t),t+=i.strings.length-2):i._$AI(e[t])),t++}}class ee{get _$AU(){return this._$AM?._$AU??this._$Cv}constructor(e,t,i,r){this.type=2,this._$AH=j,this._$AN=void 0,this._$AA=e,this._$AB=t,this._$AM=i,this.options=r,this._$Cv=r?.isConnected??!0}get parentNode(){let e=this._$AA.parentNode;const t=this._$AM;return void 0!==t&&11===e?.nodeType&&(e=t.parentNode),e}get startNode(){return this._$AA}get endNode(){return this._$AB}_$AI(e,t=this){e=J(this,e,t),E(e)?e===j||null==e||""===e?(this._$AH!==j&&this._$AR(),this._$AH=j):e!==this._$AH&&e!==G&&this._(e):void 0!==e._$litType$?this.$(e):void 0!==e.nodeType?this.T(e):(e=>R(e)||"function"==typeof e?.[Symbol.iterator])(e)?this.k(e):this._(e)}O(e){return this._$AA.parentNode.insertBefore(e,this._$AB)}T(e){this._$AH!==e&&(this._$AR(),this._$AH=this.O(e))}_(e){this._$AH!==j&&E(this._$AH)?this._$AA.nextSibling.data=e:this.T(T.createTextNode(e)),this._$AH=e}$(e){const{values:t,_$litType$:i}=e,r="number"==typeof i?this._$AC(e):(void 0===i.el&&(i.el=Z.createElement(Y(i.h,i.h[0]),this.options)),i);if(this._$AH?._$AD===r)this._$AH.p(t);else{const e=new Q(r,this),i=e.u(this.options);e.p(t),this.T(i),this._$AH=e}}_$AC(e){let t=V.get(e.strings);return void 0===t&&V.set(e.strings,t=new Z(e)),t}k(e){R(this._$AH)||(this._$AH=[],this._$AR());const t=this._$AH;let i,r=0;for(const a of e)r===t.length?t.push(i=new ee(this.O(D()),this.O(D()),this,this.options)):i=t[r],i._$AI(a),r++;r<t.length&&(this._$AR(i&&i._$AB.nextSibling,r),t.length=r)}_$AR(e=this._$AA.nextSibling,t){for(this._$AP?.(!1,!0,t);e!==this._$AB;){const t=$(e).nextSibling;$(e).remove(),e=t}}setConnected(e){void 0===this._$AM&&(this._$Cv=e,this._$AP?.(e))}}class te{get tagName(){return this.element.tagName}get _$AU(){return this._$AM._$AU}constructor(e,t,i,r,a){this.type=1,this._$AH=j,this._$AN=void 0,this.element=e,this.name=t,this._$AM=r,this.options=a,i.length>2||""!==i[0]||""!==i[1]?(this._$AH=Array(i.length-1).fill(new String),this.strings=i):this._$AH=j}_$AI(e,t=this,i,r){const a=this.strings;let s=!1;if(void 0===a)e=J(this,e,t,0),s=!E(e)||e!==this._$AH&&e!==G,s&&(this._$AH=e);else{const r=e;let n,o;for(e=a[0],n=0;n<a.length-1;n++)o=J(this,r[i+n],t,n),o===G&&(o=this._$AH[n]),s||=!E(o)||o!==this._$AH[n],o===j?e=j:e!==j&&(e+=(o??"")+a[n+1]),this._$AH[n]=o}s&&!r&&this.j(e)}j(e){e===j?this.element.removeAttribute(this.name):this.element.setAttribute(this.name,e??"")}}class ie extends te{constructor(){super(...arguments),this.type=3}j(e){this.element[this.name]=e===j?void 0:e}}class re extends te{constructor(){super(...arguments),this.type=4}j(e){this.element.toggleAttribute(this.name,!!e&&e!==j)}}class ae extends te{constructor(e,t,i,r,a){super(e,t,i,r,a),this.type=5}_$AI(e,t=this){if((e=J(this,e,t,0)??j)===G)return;const i=this._$AH,r=e===j&&i!==j||e.capture!==i.capture||e.once!==i.once||e.passive!==i.passive,a=e!==j&&(i===j||r);r&&this.element.removeEventListener(this.name,this,i),a&&this.element.addEventListener(this.name,this,e),this._$AH=e}handleEvent(e){"function"==typeof this._$AH?this._$AH.call(this.options?.host??this.element,e):this._$AH.handleEvent(e)}}class se{constructor(e,t,i){this.element=e,this.type=6,this._$AN=void 0,this._$AM=t,this.options=i}get _$AU(){return this._$AM._$AU}_$AI(e){J(this,e)}}const ne=w.litHtmlPolyfillSupport;ne?.(Z,ee),(w.litHtmlVersions??=[]).push("3.3.2");const oe=globalThis;let le=class extends y{constructor(){super(...arguments),this.renderOptions={host:this},this._$Do=void 0}createRenderRoot(){const e=super.createRenderRoot();return this.renderOptions.renderBefore??=e.firstChild,e}update(e){const t=this.render();this.hasUpdated||(this.renderOptions.isConnected=this.isConnected),super.update(e),this._$Do=((e,t,i)=>{const r=i?.renderBefore??t;let a=r._$litPart$;if(void 0===a){const e=i?.renderBefore??null;r._$litPart$=a=new ee(t.insertBefore(D(),e),e,void 0,i??{})}return a._$AI(e),a})(t,this.renderRoot,this.renderOptions)}connectedCallback(){super.connectedCallback(),this._$Do?.setConnected(!0)}disconnectedCallback(){super.disconnectedCallback(),this._$Do?.setConnected(!1)}render(){return G}};le._$litElement$=!0,le.finalized=!0,oe.litElementHydrateSupport?.({LitElement:le});const ce=oe.litElementPolyfillSupport;ce?.({LitElement:le}),(oe.litElementVersions??=[]).push("4.2.2");const de=1,he=2,pe=3,ue=4,ge=e=>(...t)=>({_$litDirective$:e,values:t});class me{constructor(e){}get _$AU(){return this._$AM._$AU}_$AT(e,t,i){this._$Ct=e,this._$AM=t,this._$Ci=i}_$AS(e,t){return this.update(e,t)}update(e,t){return this.render(...t)}}const ve=e=>void 0===e.strings,fe={},_e=ge(class extends me{constructor(e){if(super(e),e.type!==pe&&e.type!==de&&e.type!==ue)throw Error("The `live` directive is not allowed on child or event bindings");if(!ve(e))throw Error("`live` bindings can only contain a single expression")}render(e){return e}update(e,[t]){if(t===G||t===j)return t;const i=e.element,r=e.name;if(e.type===pe){if(t===i[r])return G}else if(e.type===ue){if(!!t===i.hasAttribute(r))return G}else if(e.type===de&&i.getAttribute(r)===t+"")return G;return((e,t=fe)=>{e._$AH=t})(e),t}}),be={ram:"RAM grid setpoint",permanent:"Permanent AC power",feed_in:"Maximum feed-in",hold:"Discharge hold",dc_pv:"DC PV feed-in"},xe={...be,soc:"Battery SOC",grid_power:"Measured grid power",battery_power:"Measured battery power",minimum_soc:"Minimum SOC",active_limit:"Active SOC limit",phases:"Phase count",L1:"Phase L1",L2:"Phase L2",L3:"Phase L3",meter_power:"Grid meter",import:"Import counter",export:"Export counter",hub_mode:"Hub4 mode",battery_life:"BatteryLife",dess_mode:"Dynamic ESS mode",dess_active:"Dynamic ESS active",acquired:"Charge control",scheduled:"Scheduled charge"},ye=e=>["invalid","inactive","removed","missing","stale","malformed"].includes(e)?e:"unavailable",we=["pending","sent","confirmed","mismatch","timeout","failed","blocked"],$e=new Set(["Uncertain GX control storage","Incomplete GX configuration","GX disconnected","GX connection lost","Waiting for schedule and release evidence","Waiting for permanent Idle","RAM target unavailable","Waiting for a fresh RAM ownership check","Waiting for the competing RAM override to become inactive","Unexpected RAM setpoint confirmed by reread","RAM setpoint ownership uncertain","Two consecutive RAM verification failures","Discharge override unavailable or already owned","Cannot verify ownership for discharge release","GX setting unavailable","Idle target unavailable","Unsupported setting","Unsupported target, range or device step","GX authority unavailable","GX target unavailable","Lost GX session","Lost GX session or target","GX read failed","GX write failed","Verification mismatch","Verification timeout","Verification failed","Verification blocked","External control","Unknown Hub4 mode","Keep batteries charged","Unknown BatteryLife state","Dynamic ESS enabled","Unknown Dynamic ESS mode","Dynamic ESS active","Dynamic ESS active unknown","Dynamic ESS acquired control","Dynamic ESS acquired control unknown","Scheduled charge active","Scheduled charge active unknown","Cancelled","Superseded","Refresh not due","Within deadband","Verification pending","Already matched","Permanent write cooldown","Waiting for verified feed-in"]);function ke(e){const t=e.filter(e=>Object.hasOwn(xe,e)).map(e=>xe[e]);return t.length?`Unavailable GX readings — ${t.join(", ")}`:"GX readings unavailable"}function Se(e){return $e.has(e)?e:"string"!=typeof e?"Details unavailable":e.startsWith("Unavailable GX readings: ")?ke(e.slice(25).split(", ")):e.split(", ").every(e=>$e.has(e)||/^Charge slot [0-4] (enabled|unknown)$/.test(e))?e:"Details unavailable"}function Ce({kind:e,data:t}){return"safety"===e?t.latched?"GX safety stop":"GX health":"command"===e?`${be[t.role]??"Unknown target"} · ${t.transition.replaceAll("_"," ")}`:null}function Pe(e,t,i="unknown"){return Number.isFinite(t)?"feed_in"===e&&-1===t?"Unlimited (−1)":"feed_in"===e&&0===t?"0 W (zero export)":"hold"===e?-1===t?"Released (−1)":0===t?"Held (0 W)":`${t} W`:"dc_pv"===e?t?"On (1)":"Off (0)":`${String(t).replace("-","−")} W`:i}function Ae(e,t){const{kind:i,data:r}=e,{role:a,observed:s,measured:n,limits:o,device:l}=r;return z`
    <div class="section-header">${Ce(e)}</div>
    ${"safety"===i?function(e,t){const i=e=>e?"connected":"disconnected",r=e=>e.filter(e=>Object.hasOwn(xe,e)).map(e=>xe[e]).join(", ")||"None";return z`
    <div>Mode <strong>${e.mode}</strong> · GX ${i(e.connected)}</div>
    <div>Hub ${i(e.channels.hub)} · Observer ${i(e.channels.observer)}</div>
    <div>Last communication ${t(e.last_communication)}</div>
    ${e.latched?z`<p>Stopped in ${e.previous_mode??"unknown mode"} · <strong>${Se(e.reason)}</strong></p>`:j}
    ${e.blocker?z`<div>Blocked by ${Se(e.blocker)}</div>`:j}
    ${e.conflict?z`<strong>RAM override conflict</strong>`:j}
    <div>Guards ${null==e.guards_clear?"unknown":e.guards_clear?"clear":e.conflicts.map(Se).join(", ")}</div>
    <div>Required inputs unavailable <strong>${r(e.required_unavailable)}</strong></div>
    <div>Pending cleanup <strong>${r(e.cleanup)}</strong></div>
    ${Object.entries(e.warnings).map(([e,t])=>z`<div>${be[e]??"Unknown target"} · ${Se(t)}</div>`)}
  `}(r,t):z`
      <div>${r.cleanup?"Cleanup · ":""}${r.refresh?"Refresh · ":""}${r.reason?Se(r.reason):""}</div>
      <div class="record-stats">
        <div>Requested <strong>${Pe(a,r.requested)}</strong></div>
        <div>Effective <strong>${Pe(a,r.effective)}</strong></div>
        <div>Observed <strong>${Pe(a,s?.value,s?ye(s.state):"no readback")}</strong></div>
        <div>Measured grid <strong>${Pe("grid",n.grid_power.value,ye(n.grid_power.state))}</strong></div>
        <div>Measured battery <strong>${Pe("battery",n.battery_power.value,ye(n.battery_power.state))}</strong></div>
      </div>
      ${"existing"===r.transition?z`<div>State at start · ${we.includes(r.state)?r.state:"unknown"}</div>`:j}
      ${r.sent_at?z`
        <div>Sent ${t(r.sent_at)}</div>
        <div>Verification attempts ${r.reads} · Deadline ${t(r.deadline)}</div>
      `:j}
      ${s?z`<div>Observed ${t(s.received_at)}</div>`:j}
      ${null==r.delay_seconds?j:z`<div>
        ${"confirmed"===r.transition?"Confirmation delay":"Readback delay"} ${r.delay_seconds} s
      </div>`}
      ${o?z`
        <div>Grid limits ${Pe("ram",o.minimum)} to ${Pe("ram",o.maximum)}</div>
        <div>Maximum feed-in ${Pe("feed_in",o.feed_in,"unverified")} · Deadband ${Pe("ram",o.deadband)}</div>
        ${null==o.price_outage_limit?j:z`<div>Price outage limit ${Pe("feed_in",o.price_outage_limit)}</div>`}
      `:j}
      ${l&&"dc_pv"!==a?z`
        <div>Device range ${l.minimum} to ${l.maximum} W · Step ${l.step} W</div>
      `:j}
      ${r.command_id?z`<div>Command ${r.command_id}</div>`:j}
      <div>Decision ${r.decision_id??"unavailable"}</div>
      <p>Confirmation means a matching observation. It cannot identify the writer or establish achieved power.</p>
    `}
  `}const Me=(e,t)=>{const i=e._$AN;if(void 0===i)return!1;for(const e of i)e._$AO?.(t,!1),Me(e,t);return!0},Te=e=>{let t,i;do{if(void 0===(t=e._$AM))break;i=t._$AN,i.delete(e),e=t}while(0===i?.size)},De=e=>{for(let t;t=e._$AM;e=t){let i=t._$AN;if(void 0===i)t._$AN=i=new Set;else if(i.has(e))break;i.add(e),Fe(t)}};function Ee(e){void 0!==this._$AN?(Te(this),this._$AM=e,De(this)):this._$AM=e}function Re(e,t=!1,i=0){const r=this._$AH,a=this._$AN;if(void 0!==a&&0!==a.size)if(t)if(Array.isArray(r))for(let e=i;e<r.length;e++)Me(r[e],!1),Te(r[e]);else null!=r&&(Me(r,!1),Te(r));else Me(this,e)}const Fe=e=>{e.type==he&&(e._$AP??=Re,e._$AQ??=Ee)};class Oe extends me{constructor(){super(...arguments),this._$AN=void 0}_$AT(e,t,i){super._$AT(e,t,i),De(this),this.isConnected=e._$AU}_$AO(e,t=!0){e!==this.isConnected&&(this.isConnected=e,e?this.reconnected?.():this.disconnected?.()),t&&(Me(this,e),Te(this))}setValue(e){if(ve(this._$Ct))this._$Ct._$AI(e,this);else{const t=[...this._$Ct._$AH];t[this._$Ci]=e,this._$Ct._$AI(t,this,0)}}disconnected(){}reconnected(){}}class We{}const He=new WeakMap,Ne=ge(class extends Oe{render(e){return j}update(e,[t]){const i=t!==this.G;return i&&void 0!==this.G&&this.rt(void 0),(i||this.lt!==this.ct)&&(this.G=t,this.ht=e.options?.host,this.rt(this.ct=e.element)),j}rt(e){if(this.isConnected||(e=void 0),"function"==typeof this.G){const t=this.ht??globalThis;let i=He.get(t);void 0===i&&(i=new WeakMap,He.set(t,i)),void 0!==i.get(this.G)&&this.G.call(this.ht,void 0),i.set(this.G,e),void 0!==e&&this.G.call(this.ht,e)}else this.G.value=e}get lt(){return"function"==typeof this.G?He.get(this.ht??globalThis)?.get(this.G):this.G?.value}disconnected(){this.lt===this.ct&&this.rt(void 0)}reconnected(){this.rt(this.ct)}}),Ie=[["Power","W",{grid_power:"Grid",battery_power:"Battery",solar_surplus:"Solar surplus"}],["SOC","%",{soc:"SOC",min_soc:"Min",max_soc:"Max",minimum_soc:"ESS minimum",active_limit:"Active limit"}],["Setpoint","W",{target_setpoint:"Calculated",sent:"Sent",observed:"Observed"}],["Prices","EUR/kWh",{buy_price:"Buy",sell_price:"Sell"}]],Ue={mode:"Mode",desired_action:"Desired Action",dispatch:"Dispatch",scheduled:"Scheduled demand",plan:"Fixed plan"},qe=["#2584d5","#d97510","#139978","#b9529e","#9170db"];function Be(e){return 1e3*Date.parse(e)+Number((e.match(/\.(\d+)/)?.[1]??"").padEnd(6,"0").slice(3,6))}function ze({start:e,end:t},i){if(i<=0)return e;if(i>=1)return t;const r=Be(e)+Math.round((Be(t)-Be(e))*i);return new Date(Math.floor(r/1e3)).toISOString().slice(0,-1)+String(r%1e3).padStart(3,"0")+"Z"}function Le(e,t){return z`<span><i style=${"background:"+t}></i>${e}</span>`}const Ge={fault:["Fault","#d7373f"],change:["Change","#2584d5"],note:["Private note","#9170db"],marker:["Event marker","#139978"],gap:["Gap","#92979f"]};const je={critical:"Critical",warning:"Warning",observation:"Observation"};class Ve{constructor(e,t,i,r,a){this.session_id=e,this.cursor=new We,this.callWS=t,this.update=i,this.notes=a,this.exports=r}async load(e={}){this.exports.close(this.session_id);const t=this.request={type:"victron_charge_control/recording_chart",session_id:this.session_id,...e};this.selection=this.plots=this.error=null,this.update();try{const e=await this.callWS(t);if(this.request!==t)return;this.data=e,this.plots=function({start:e,end:t,series:i,markers:r},a){const s=Be(e),n=Math.max(1,Be(t)-s),o=e=>1e3*(Be(e)-s)/n;return z`
    ${Ie.map(([e,t,r])=>{const a=Object.entries(r).map(([e,t],r)=>({name:t,points:i[e]??[],color:qe[r]})),s=a.flatMap(e=>e.points.map(([,e])=>e)).filter(Number.isFinite),n=Math.max(...s),l=Math.min(...s),c=e=>n===l?32:60-56*(e-l)/(n-l);return z`
        <div class="plot-key">
          <strong>${e}</strong>
          ${s.length?`${l}${l===n?"":" – "+n} ${t}`:"Unavailable"}
          ${a.map(({name:e,color:t,points:i})=>i.some(([,e])=>null!=e)?Le(e,t):z`<span>${e} —</span>`)}
        </div>
        ${s.length?L`
          <svg class="plot" viewBox="0 0 1000 64" preserveAspectRatio="none" role="img" aria-label=${e}>
            ${n>0&&l<0?L`<path stroke="var(--vcc-border)" d=${`M0 ${c(0)}H1000`} />`:j}
            ${a.map(({name:e,points:t,color:i})=>{let r="",a=!0;for(const[e,i]of t){if(null==i){a=!0;continue}const t=`${o(e)} ${c(i)}`;r+=a?`M${t}h.01`:`L${t}`,a=!1}return L`<path aria-label=${e} fill="none" stroke=${i} stroke-width="2"
                stroke-linecap="round" vector-effect="non-scaling-stroke" d=${r} />`})}
          </svg>`:j}
      `})}
    ${Object.entries(Ue).map(([e,r])=>{const a=i[e]??[],s=[...new Set(a.map(([,e])=>e).filter(e=>null!=e))];return z`
        <div class="plot-key"><strong>${r}</strong>
          ${s.length?s.map((e,t)=>Le(e,qe[t%qe.length])):"Unavailable"}
        </div>
        ${s.length?L`
          <svg class="plot bands" viewBox="0 0 1000 10" preserveAspectRatio="none" role="img" aria-label=${r}>
            ${a.map(([e,i],r)=>null==i?j:L`
              <rect x=${o(e)} width=${Math.max(1,o(a[r+1]?.[0]??t)-o(e))} height="10"
                fill=${qe[s.indexOf(i)%qe.length]} />`)}
          </svg>`:j}
      `})}
    ${r.length?z`
      <div class="plot-key">
        ${Object.values(Ge).map(([e,t])=>Le(e,t))}
      </div>
      <svg class="plot markers" viewBox="0 0 1000 50" preserveAspectRatio="none" aria-hidden="true">
        ${r.map(e=>L`
          <rect x=${Math.max(0,Math.min(990,o(e.timestamp)-5))} y=${10*Object.keys(Ge).indexOf(e.kind)}
            fill=${Ge[e.kind][1]} width="10" height="10"
            @click=${t=>(t.stopPropagation(),a(e))} />`)}
      </svg>
      ${r.filter(e=>e.gap_start&&e.gap_end).map(e=>z`
        <div class="plot-gap" style=${`left:${o(e.gap_start)/10}%;width:${(o(e.gap_end)-o(e.gap_start))/10}%`}></div>`)}
    `:j}
    <div class="plot-axis"><span>${e.slice(11,19)}</span> UTC <span>${t.slice(11,19)}</span></div>
  `}(e,e=>this.select(e))}catch{if(this.request!==t)return;this.error=!0}this.update()}async select(e){const{sequence:t,timestamp:i}=e,{start:r,end:a}=this.data,s=this.selection={timestamp:i,item:e};this.update();try{s.point=await this.callWS({type:"victron_charge_control/recording_point",session_id:this.session_id,start:r,end:a,...null==t?{at:i}:{sequence:t}});const{row:e}=s.point;if(null!=t&&(s.timestamp=e?.timestamp??i),this.selection===s&&e?.has_note){const t=await this.notes(e.sequence);s.note=t?.[e.sequence]}}catch{s.error=!0}this.update()}findings(e){const{findings:t,severity:i}=this.data;return z`
      <div class="section-header">Retrospective findings</div>
      <div class="plot-key">
        ${Object.entries(je).map(([e,t])=>z`<strong data-severity=${e}>${t} ${i[e]??0}</strong>`)}
      </div>
      ${t.length?z`
        <p>These are leads for investigation. Select one to inspect the recorded evidence.</p>
        <div class="plot-findings">
          ${t.map(t=>z`
            <button aria-current=${this.selection?.item===t} @click=${()=>(this.cursor.value?.focus(),this.select(t))}>
              <strong data-severity=${t.severity}>${je[t.severity]}</strong> · ${t.rule} v${t.version}
              <div>${e(t.timestamp)} · #${t.sequence}</div>
              <div>Threshold · ${t.threshold}</div>
              <div>${t.evidence}</div>
            </button>
          `)}
        </div>
        ${t.length<Object.values(i).reduce((e,t)=>e+t,0)?z`<p>Showing ${t.length} findings. Narrow the range to see more.</p>`:j}
      `:j}
    `}markers(e){const{markers:t}=this.data;return t.length?z`
      ${t.some(e=>e.group_end)?z`
        <p>Some gaps are grouped. Only the first gap in each group is shaded. Select a group to zoom in.</p>
      `:j}
      <label>Jump to marker
        <select @change=${e=>{const i=t.find(t=>t.sequence===Number(e.target.value));if(e.target.value="",i)return this.select(i)}}>
          <option value="" disabled selected>Choose an event</option>
          ${t.map(t=>z`
            <option value=${t.sequence}>${Ge[t.kind][0]} ${t.count>1?"×"+t.count:""}
              · ${e(t.timestamp)} · #${t.sequence}</option>`)}
        </select>
      </label>
    `:j}evidence(e,t){const i=this.selection;if(!i||i.dragging)return j;if(i.error)return z`<p role="alert">Could not load this point.</p>`;if(!i.point)return z`<p role="status">Loading evidence…</p>`;const{previous:r,next:a}=i.point,s=i.item.group_end?i.item:this.data.markers.find(e=>e.group_end&&Be(e.gap_start)<=Be(t)&&Be(t)<=Be(e.group_end)),n=(e,i)=>z`
      <button ?disabled=${null==i} @click=${()=>this.select({sequence:i,timestamp:t})}>${e}</button>`;return z`
      <div class="record-presets">${n("Previous row",r)}${n("Next row",a)}</div>
      ${this.data.markers.some(e=>e.gap_start&&Be(e.gap_start)<=Be(t)&&Be(t)<Be(e.gap_end))?z`<p>Cursor inside a gap. Earlier evidence may be outdated.</p>`:j}
      ${s?z`
        <button @click=${()=>this.load({start:s.gap_start,end:s.group_end})}>Zoom to grouped gaps</button>
      `:j}
      ${e(i.point,i.note)}
    `}render(e,t,i,r){if(this.error)return z`<p role="alert">Could not load charts.</p>`;if(!this.plots)return z`<p role="status">Loading charts…</p>`;const{start:a,end:s}=this.data,n=this.selection?.timestamp??a,o=(Be(n)-Be(a))/Math.max(1,Be(s)-Be(a)),l=(e,t)=>z`
      <button ?disabled=${o<=0||o>=1} @click=${()=>this.load(t)}>${e}</button>`;return z`
      ${this.findings(i)}
      <div class="section-header">Timeline · UTC
        ${this.data.time_zone?z`<span>Recorded in ${this.data.time_zone}</span>`:j}
      </div>
      <div>${i(a)} – ${i(s)}</div>
      <p>Tap a chart or move the cursor to inspect the last recorded row at that time.</p>
      <div class="plot-area" @click=${e=>{const{left:t,width:i}=e.currentTarget.getBoundingClientRect();return this.select({timestamp:ze(this.data,(e.clientX-t)/i)})}}>
        ${this.plots}
        <div class="plot-cursor" style=${"left:"+100*o+"%"}></div>
      </div>
      <input ${Ne(this.cursor)} class="plot-slider" aria-label="Chart cursor" aria-valuetext=${i(n)}
        type="range" min="0" max="1000" .value=${String(Math.round(1e3*o))}
        @input=${e=>{this.selection={timestamp:ze(this.data,e.target.value/1e3),dragging:!0},this.update()}}
        @change=${e=>this.select({timestamp:ze(this.data,e.target.value/1e3)})}>
      <div>Cursor · ${i(n)}</div>
      <div class="record-presets">
        ${l("Set start",{start:n,end:s})}
        ${l("Set end",{start:a,end:n})}
        ${z`<button @click=${()=>this.load()}>Whole recording</button>`}
      </div>
      ${this.markers(i)}
      ${this.exports.render(e,t,i,this.data)}
      ${this.evidence(r,n)}
    `}}const Xe=new Map([[400,"Check the start and end times. Use Z or an explicit UTC offset."],[401,"Sign in as an active administrator."],[403,"An active administrator is required."],[404,"Recording no longer available."],[409,"Unsupported recording format. Only the unfiltered Personal original is available."],[412,"The recording has changed. Preview the updated recording before sharing."],[429,"Another export is in progress. Try again shortly."],[507,"Insufficient storage for the ZIP. Try a shorter interval."]]);class Ye{constructor(e,t){this.fetchWithAuth=e,this.update=t}sync(e){e?.some(e=>e.session_id===this.form?.session_id&&e.total_rows===this.form.rows)||(this.form=null)}edit(e,t){this.form[e]=t,"variant"===e&&(this.form.include_notes=!1),this.form.preview=this.form.message=this.form.error=this.form.report=null,this.update()}async submit(e){const t=this.form;if(!t||t.pending)return;const{session_id:i,variant:r,include_notes:a,start:s,end:n,context:o}=t,l={session_id:i,action:e};"original"!==e&&(Object.assign(l,{expected_rows:t.rows,variant:r,include_notes:a,context_seconds:Number(o)}),s.trim()&&(l.start=s.trim()),n.trim()&&(l.end=n.trim())),t.message=t.error=t.report=null,t.pending=!0,this.update();try{const i=await this.fetchWithAuth("/api/victron_charge_control/export",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(l)});if(this.form!==t)return;if(!i.ok)return t.error=Xe.get(i.status)??"Export failed. The recording is unchanged.",t.preview=null,void(t.unsupported=409===i.status);if("preview"===e)return void(t.preview=await i.json());if(a&&(t.include_notes=!1,t.preview=null),"report"===e){const{report:e}=await i.json();if(this.form!==t)return;try{await window.navigator.clipboard.writeText(e),t.message="Report copied."}catch{t.report=e,t.error="Clipboard unavailable. Select and copy the report below."}}else{const a=await i.blob();this.form===t&&function(e,t){const i=window.document.createElement("a");i.href=window.URL.createObjectURL(e),i.download=`victron-${t}.zip`;try{i.click()}finally{window.URL.revokeObjectURL(i.href)}}(a,"original"===e?"personal-original":r)}}catch{t.error="Export failed. The recording is unchanged."}finally{t.pending=!1,this.update()}}close(e){this.form?.session_id===e&&(this.form=null)}render(e,t,i,r){const a=e.session_id===this.form?.session_id,s=this.form,n=s?.preview,o=(e,t)=>z`<button ?disabled=${s.pending}
      @click=${()=>this.submit(t)}>${e}</button>`,l=(e,t)=>z`<label>${e}
      <input type="text" placeholder="YYYY-MM-DDThh:mm:ssZ" .value=${_e(s[t])} ?disabled=${s.pending}
        @input=${e=>this.edit(t,e.target.value)}>
    </label>`;return z`
      <button aria-expanded=${a} @click=${()=>{this.form=a?null:{session_id:e.session_id,rows:e.total_rows,variant:"support",include_notes:!1,start:r?.start??"",end:r?.end??"",context:"0"},this.update()}}>${a?"Close export":r?"Export this range":"Export recording"}</button>
      ${a?z`
        <p>Consumption patterns, exact times and prices can reveal household activity. Review any free text before sharing.</p>
        ${s.unsupported?o("Download Personal original","original"):z`
          <label>Export variant
            <select .value=${_e(s.variant)} ?disabled=${s.pending}
              @change=${e=>this.edit("variant",e.target.value)}>
              <option value="support">Support</option>
              <option value="personal">Personal</option>
            </select>
          </label>
          ${z`<label>Include note text once
            <input type="checkbox" .checked=${_e(s.include_notes)} ?disabled=${s.pending}
              @change=${e=>this.edit("include_notes",e.target.checked)}>
          </label>`}
          <p>Leave both times blank for the whole recording. Use ISO dates with Z or a UTC offset such as +02:00.</p>
          ${l("Start time","start")}
          ${l("End time","end")}
          <label>Preceding seconds
            <input type="number" min="0" max="86400" .value=${_e(s.context)} ?disabled=${s.pending}
              @input=${e=>this.edit("context",e.target.value)}>
          </label>
          ${o("Preview export","preview")}
          ${n?z`
            <p>Included from ${i(n.start)} to ${i(n.end)}</p>
            <div class="record-stats">${t(n.coverage)}</div>
            ${n.context_truncated?z`<p>Preceding history is shorter than requested.</p>`:j}
            ${n.missing_context.length?z`<p>Missing context · ${n.missing_context.join(", ")}</p>`:j}
            <div class="record-presets">${o("Download ZIP","download")}${o("Copy report","report")}</div>
          `:j}
        `}
        ${s.pending?z`<p role="status">Preparing export…</p>`:j}
        ${s.message?z`<p role="status">${s.message}</p>`:j}
        ${s.error?z`<p role="alert">${s.error}</p>`:j}
        ${s.report?z`<textarea readonly aria-label="Incident report" .value=${s.report}></textarea>`:j}
      `:j}
    `}}class Ke{constructor(e,t,i,{offline:r=null,expirePending:a=!1}={}){this.read=e,this.period=i,this.offline=r,this.expirePending=a,this.onState=t,this.generation=0,this.onReady=()=>this.start(),this.onDisconnected=()=>this.pause()}setActive(e,t){this.active===e&&this.connection===t||(this.stop(),this.active=e,this.connection=t,e&&(t?.addEventListener?.("ready",this.onReady),t?.addEventListener?.("disconnected",this.onDisconnected),!1!==t?.connected?this.start():this.pause()))}start(){this.active&&(clearInterval(this.timer),this.timer=setInterval(()=>{this.expirePending&&this.pending&&this.onState(this.offline),this.refresh()},this.period),this.refresh())}cancel(){clearInterval(this.timer),this.timer=null,this.pending=!1,this.generation++}pause(){this.cancel(),this.onState(this.offline)}async refresh(){if(!this.active||null==this.timer)return;this.pending=!0;const e=++this.generation;let t;try{t=await this.read()}catch{t=this.offline}this.active&&e===this.generation&&(this.pending=!1,this.onState(t))}stop(){this.cancel(),this.connection?.removeEventListener?.("ready",this.onReady),this.connection?.removeEventListener?.("disconnected",this.onDisconnected),this.active=!1}}const Ze="victron_charge_control/markers",Je="victron_charge_control/recording",Qe=new Map([["recording_insufficient_space","Insufficient recording space"],["recording_storage_unavailable","Recording storage unavailable"],["recording_shutting_down","Controller is shutting down"],["recording_not_found","Recording not found"],["recording_already_running","A recording is already running"],["recording_protected_limit","Protected recordings prevent cleanup. Unprotect a recording or raise the limits."],["recording_invalid_settings","Settings require configure or start"],["recording_ring_required","Enable or enlarge the ring to cover the requested history, or set Before incident to zero."],["ring_empty","The ring buffer is empty"],["marker_inactive","No active recording or enabled ring buffer"],["recording_inactive","No active recording"],["recording_start_failed","Could not start recording"]]),et={watchdog:"Watchdog trip",disconnect:"GX disconnect",verification:"Repeated verification failures",conflict:"Control conflict",required_sensor:"Required sensor unavailable",action_changes:"Repeated action changes",oscillation:"Setpoint oscillation",feedback:"Battery feedback unavailable",import_excess:"Measured import above ceiling"},tt={trigger:"Trigger",repeat:"Repeat",recovered:"Recovered",early_stop:"Stopped early"},it=50,rt={high_detail:"High Detail · 1 s",standard:"Standard · 5 s",long_term:"Long Term · 30 s"},at=[[15,"15 min"],[60,"1 h"],[360,"6 h"],[1440,"24 h"]];function st(e){return e?e.replace("T"," ").replace(/(Z|\+00:00)$/," UTC"):"Unknown"}function nt(e){return[e/3600,e/60%60,e%60].map(e=>String(Math.floor(e)).padStart(2,"0")).join(":")}function ot(e){return e<1e3?`${e} B`:e<1e6?`${(e/1e3).toFixed(1)} kB`:`${(e/1e6).toFixed(1)} MB`}function lt(e){return z`
    <div>Dropped samples <strong>${e.dropped_samples}</strong></div>
    <div>Dropped events <strong>${e.dropped_events}</strong></div>
    ${e.unknown_loss?z`<strong>Unknown loss</strong>`:j}
  `}function ct([e,t]){const i=e.replaceAll("_"," ").replace(/\b(soc|gx|pv|ess)\b/g,e=>e.toUpperCase()),r=null==t.value?t.state:`${t.value}${t.unit?" "+t.unit:""}${"valid"===t.state?"":" · "+t.state}`;return z`
    <details>
      <summary><span>${i[0].toUpperCase()+i.slice(1)}</span> <strong>${r}</strong></summary>
      <div>${t.source} · ${t.state} · Age ${null==t.age_seconds?"unknown":t.age_seconds+" s"}</div>
      <div>Reported ${st(t.reported_at)}</div>
      <div>Received ${st(t.received_at)}</div>
    </details>
  `}const dt={setting_w:"Base power",pv_charge_w:"PV charge",surplus_w:"Solar surplus",grid_consumer_w:"Grid Consumer",battery_feedback_w:"Battery feedback",site_load_w:"Site load",meter_fallback_w:"Meter fallback",limits_w:"Limits",sell_ct_per_kwh:"Sell",buy_ct_per_kwh:"Buy",buy_eur_per_kwh:"Buy",sell_eur_per_kwh:"Sell",target_setpoint_w:"Target Setpoint",desired_action:"Desired Action",confirmed_action:"After confirmation",provisional_action:"Provisional action",previous_latches:"Previous SOC latches",latches:"SOC latches"},ht={solar_only:"Solar only · The Min SOC latch removes battery discharge while surplus can still be exported.",min_soc:"Min SOC protection blocks discharge.",max_soc:"Max SOC protection blocks charging until SOC falls below the release threshold.",grid_meter_unavailable:"Grid meter unavailable · Grid charging paused.",import_limit_reached:"Import ceiling reached · Grid charging paused.",awaiting_confirmation:"Awaiting confirmation before changing the published action.",sell_price_unavailable:"Sell price unavailable · No new feed-in limit requested.",battery_feedback:"Battery feedback replaces solar and Grid Consumer adjustments.",feedback_unavailable:"Battery feedback unavailable · Using fallback control."};function pt(e){const t=e.replace(/_(w|kw|pct|ct_per_kwh|eur_per_kwh)$/,"").replaceAll("_"," ").replace(/\b(soc|gx|pv|dc)\b/g,e=>e.toUpperCase());return dt[e]??t[0].toUpperCase()+t.slice(1)}function ut(e,t){return null==t?"Unavailable":"boolean"==typeof t?t?"Yes":"No":"object"==typeof t?Array.isArray(t)&&!t.length?"None":Array.isArray(t)?t.every(e=>"object"!=typeof e)?t.join(" · ")+(e.endsWith("_w")?" W":""):z`<details><summary>${t.length} intervals</summary>
      ${t.map(e=>z`<div>${ut("",e)}</div>`)}</details>`:gt(t):e.endsWith("_ct_per_kwh")||e.endsWith("price_threshold")?t+" ct/kWh":e.endsWith("_eur_per_kwh")?t+" EUR/kWh":e.endsWith("_kw")?t+" kW":e.endsWith("_w")||/_(power|setpoint|feed_in|deadband)$/.test(e)?t+" W":e.endsWith("_seconds")?t+" s":/(^soc$|_soc$|_pct$|hysteresis$|_share$|_offset$|recovery_target$)/.test(e)?t+"%":t}function gt(e){return z`<div class="record-stats">${Object.entries(e).map(([e,t])=>z`
    <div><span>${pt(e)}</span> <strong>${ut(e,t)}</strong></div>`)}</div>`}function mt(e,t,i){const{decision_id:r,revision:a,reasons:s=[],calculation:n,desired_action:o,dispatch:l,provisional_action:c,confirmed_action:d,target_setpoint_w:h,unconstrained_w:p,demand:u,previous_latches:g,latches:m,...v}=e.data;return z`
    <div class="section-header">${i?"Linked decision":"Last decision"} <span>#${e.sequence}</span></div>
    <div>${st(e.timestamp)} · Local UTC${e.local_offset}</div>
    ${gt({desired_action:o,dispatch:l??"None",target_setpoint_w:h})}
    ${s.map(e=>z`<div>${ht[e]??pt(e)}</div>`)}
    <details><summary>Demand and SOC protection</summary>
      ${gt({provisional_action:c,confirmed_action:d,demand:u,previous_latches:g,latches:m})}
    </details>
    <details><summary>Setpoint calculation</summary>
      ${n?gt({...n,unconstrained_w:p,target_setpoint_w:h}):"Calculation unavailable"}
    </details>
    <details><summary>Decision inputs and timers</summary>${gt(v)}</details>
    ${t?z`<details><summary>Settings at decision</summary>
      ${gt(t.values)}<div>Revision ${a} · ${t.origin}</div></details>`:z`<p>Settings unavailable for this decision.</p>`}
    <div>Decision ${r}</div>
  `}function vt({kind:e,data:t,has_note:i},r){return"incident"===e?z`
    <strong>${et[t.fault]} · ${tt[t.phase]} · Rules v${t.version}</strong>
  `:"marker"===e?z`<strong>Event marker</strong>
    ${i?z`<p class="record-note">${r??"Private note unavailable."}</p>`:j}`:"decision"===e?j:"settings"===e?function({origin:e,revision:t,values:i,changes:r={}}){return z`
    <strong>Settings · ${e}</strong>
    ${Object.entries(r).map(([e,t])=>z`
      <div>${pt(e)} ${ut(e,t.old)} → ${ut(e,t.new)}</div>`)}
    <details><summary>Revision ${t}</summary>${gt(i)}</details>
  `}(t):"command"===e||"safety"===e?Ae({kind:e,data:t},st):"gap"===e?z`
    ${"cooldown"===t.reason?"No samples · Same-fault cooldown":j}
    ${"restart"===t.reason?"Home Assistant restart or reload":j}
    <strong>Gap from ${t.from_seconds} s to ${t.to_seconds} s</strong>
    ${lt(t)}
  `:Object.entries(t).map(ct)}function ft({row:e,decision:t,settings:i,commands:r,commands_truncated:a},s){return z`
    ${e?z`
      <div class="section-header">Recorded row #${e.sequence} <span>${Ce(e)??e.kind}</span></div>
      <div>${st(e.timestamp)} · Local UTC${e.local_offset}</div>
    `:z`<p>No row recorded at or before this time in the selected range.</p>`}
    ${t?.context?z`<p>Before the selected range</p>`:j}
    ${t?mt(t,i?.data,"command"===e?.kind):z`<p>Decision unavailable for this point.</p>`}
    ${r.length?z`
      <div class="section-header">GX commands in range</div>
      ${a?z`<p>Showing ${r.length} command transitions. Narrow the range to see omitted transitions.</p>`:j}
      ${r.map(e=>z`
        <div>#${e.sequence} · ${st(e.timestamp)}</div>
        ${Ae(e,st)}
      `)}
    `:z`<p>No linked command recorded in this range.</p>`}
    ${e&&"command"!==e.kind?vt(e,s):j}
  `}function _t(e){if(!e.incidents?.length)return j;const t=e.sampling_seconds??e.elapsed_seconds??e.duration_seconds,i=t=>(Date.parse(t.timestamp)-Date.parse(e.started_at))/1e3,r=e.incidents.filter(e=>"trigger"===e.phase);return z`
    <strong>${e.automatic?"Automatic":"Manual"} · ${et[r[0].fault]}</strong>
    ${e.early_stop?z`<p>Post-event capture stopped early</p>`:j}
    ${e.coverage_limited?z`<p>Post-event coverage limited by the recording deadline.</p>`:j}
    <details>
      <summary>Incident timeline · ${e.incidents.length} events</summary>
      ${r.map(r=>{const a=Math.min(r.requested_after_seconds,Math.max(0,t-i(r)));return z`
          <strong>${et[r.fault]} · Rules v${r.version}</strong>
          <div>Before ${nt(r.before_seconds)} of ${nt(r.requested_before_seconds)}</div>
          <div>After ${nt(a)} of ${nt(r.requested_after_seconds)}</div>
          ${e.incidents.filter(e=>e.incident_id===r.incident_id).map(e=>z`
            <div>${st(e.timestamp)} · ${tt[e.phase]}
              ${i(e)>t+.001?" · No samples":j}</div>`)}
        `})}
      ${e.timeline_limited?z`<p>Timeline limited · Additional events may be missing.</p>`:j}
    </details>
  `}function bt(e){return z`
    <div>Samples <strong>${e.samples} / ${e.expected_samples}</strong></div>
    ${e.expected_samples?z`<div>Complete <strong>${(100*e.samples/e.expected_samples).toFixed(1)}%</strong></div>`:j}
    ${lt(e)}
  `}class xt{constructor(e,t,i,r,a,s={}){this.folds=s,this.exports=new Ye(a,i),this.callApi=t,this.callWS=e,this.requestUpdate=i,this.poller=new Ke(()=>e({type:Je,action:"status"}),e=>{e||(this.pending=null,this.deleting=null),this.pending||this.setState(e),i()},5e3,{expirePending:!0}),this.poller.setActive(!0,r)}stop(){this.detail=null,this.exports.sync(null),this.poller.stop()}setState(e){this.exports.sync(e?.recordings),this.detail&&!e?.recordings.some(e=>e.session_id===this.detail.id&&e.total_rows===this.detail.rows)&&(this.detail=null),e?.settings.ring_enabled||(this.lookback=""),(this.state?.settings.ring_enabled!==e?.settings.ring_enabled||this.state?.status.active!==e?.status.active||e?.status.active&&this.state?.status.session_id!==e.status.session_id)&&(this.note=""),this.state=e}async command(e,t={}){if("start"===e&&null!=this.invalidDuration)return;if(null!=t.duration_minutes&&(this.invalidDuration=null),"configure"===this.pending?.action&&"start"===e)return this.pending.start=!0,void this.requestUpdate();if(this.pending||!this.state)return;this.error=null;const i=this.pending={action:e};this.requestUpdate();try{const r=["protect","unprotect","delete"].includes(e)?Je+"_manage":Je,a="mark"===e&&t.comment?await this.callApi("POST",Ze,t):await this.callWS({type:r,action:e,...t});if(this.pending!==i)return;this.setState(a),"mark"===e&&(this.note="")}catch(e){if(this.pending!==i)return;this.error=Qe.get(e?.code)??"Recording request failed."}this.pending=null,this.requestUpdate(),i.start&&!this.error&&this.poller.active&&!this.state.status.active?await this.command("start"):this.poller.refresh()}duration(e){return z`
      <label>Duration in minutes
        <input type="number" inputmode="numeric" min="15" max="1440"
          .value=${this.invalidDuration??String(e)} ?disabled=${!!this.pending}
          @change=${t=>{const i=Number(t.target.value);if(Number.isInteger(i)&&i>=15&&i<=1440)return t.target.value=e,this.command("configure",{duration_minutes:i});this.invalidDuration=t.target.value,this.requestUpdate()}}>
      </label>
      <div class="record-presets">
        ${at.map(([t,i])=>z`
          <button aria-pressed=${e===t} ?disabled=${!!this.pending}
            @click=${()=>this.command("configure",{duration_minutes:t})}>${i}</button>`)}
      </div>
    `}profile(e){return z`
      <label>Measurement profile
        <select .value=${_e(e)} ?disabled=${!!this.pending}
          @change=${e=>this.command("configure",{profile:e.target.value})}>
          ${Object.entries(rt).map(([t,i])=>z`
            <option value=${t} ?selected=${t===e}>${i}</option>`)}
        </select>
      </label>
    `}active(e){return z`
      <div class="record-heading">
        <ha-icon icon="mdi:record-circle" class="record-live"></ha-icon>Recording
        <span>${rt[e.profile]}</span>
      </div>
      <progress aria-label="Recording progress" value=${e.elapsed_seconds}
        max=${e.elapsed_seconds+e.remaining_seconds}></progress>
      <div class="record-stats">
        <div>Elapsed <strong>${nt(e.elapsed_seconds)}</strong></div>
        <div>Remaining <strong>${nt(e.remaining_seconds)}</strong></div>
        <div>Size <strong>${ot(e.size_bytes)}</strong></div>
        ${bt(e)}
      </div>
      ${_t(e)}
      <button class="record-action" ?disabled=${!!this.pending}
        @click=${()=>this.command("stop")}><ha-icon icon="mdi:stop"></ha-icon>Stop & Save</button>
    `}idle(e){return z`
      <div class="record-heading">
        <ha-icon icon="mdi:timer-outline"></ha-icon>Timed recording <span>Idle</span>
      </div>
      ${this.duration(e.duration_minutes)}
      ${this.profile(e.profile)}
      <button class="record-action" ?disabled=${null!=this.invalidDuration||"start"===this.pending?.action||this.pending?.start}
        @click=${()=>this.command("start")}><ha-icon icon="mdi:record-circle-outline"></ha-icon>Start recording</button>
    `}notes(e,t,i){const r=`${Ze}?session_id=${encodeURIComponent(e)}&offset=${t}&limit=${i}`;return this.callApi("GET",r).catch(()=>null)}async inspect(e,t=0){this.detail?.chart&&this.exports.close(this.detail.id);const i=this.state.recordings.find(t=>t.session_id===e)?.total_rows,r=this.detail={id:e,rows:i,offset:t,index:0};this.requestUpdate();try{r.page=await this.callWS({type:Je+"_details",session_id:e,offset:t,limit:it}),this.detail===r&&r.page.rows.some(e=>e.has_note)&&(r.notes=await this.notes(e,t,it))}catch{r.error=!0}this.requestUpdate()}pages(e,{id:t,offset:i,page:r}){const a=Math.floor(i/it)+1,s=Math.ceil(e/it);return s<=1?j:z`
      <div class="record-pages">
        <button aria-label="Previous page" ?disabled=${!i}
          @click=${()=>this.inspect(t,i-it)}>‹</button>
        <label>Page
          <input type="number" inputmode="numeric" min="1" max=${s} aria-label="Page number"
            .value=${String(a)} @change=${e=>{const i=Number(e.target.value);if(Number.isInteger(i)&&i>=1&&i<=s)return this.inspect(t,(i-1)*it);e.target.value=a}}>
          of ${s}
        </label>
        <button aria-label="Next page" ?disabled=${null==r.next_offset}
          @click=${()=>this.inspect(t,r.next_offset)}>›</button>
      </div>
    `}details(e,t){const{page:i,index:r,error:a}=t;if(a)return z`<p role="alert">Could not load this recording.</p>`;if(!i)return z`<p>Loading readings…</p>`;const s=i.rows[r];return s?z`
      ${this.pages(e,t)}
      <label>Recorded row
        <select @change=${e=>{this.detail.index=Number(e.target.value),this.requestUpdate()}}>
          ${i.rows.map((e,t)=>z`
            <option value=${t} ?selected=${r===t}>#${e.sequence} · ${Ce(e)??e.kind} · +${e.elapsed_seconds} s</option>`)}
        </select>
      </label>
      ${s.context?z`<p>Context from before the recording window</p>`:j}
      <p>${st(s.timestamp)} · Local UTC${s.local_offset}</p>
      ${function(e,t){const i="command"===e.rows[t].kind;let r;if(i){const i=e.rows[t].data.decision_id;if(!i)return j;if(r=e.rows.find(e=>"decision"===e.kind&&e.data.decision_id===i)??e.linked_decisions?.[i],!r)return z`<p>Linked decision unavailable for this command.</p>`}else if(r=e.rows.slice(0,t+1).findLast(e=>"decision"===e.kind)??e.preceding_decision,!r)return z`<p>No decision recorded at or before this point.</p>`;const a=r.data.revision;return mt(r,e.rows.find(e=>"settings"===e.kind&&e.data.revision===a)?.data??e.revisions?.[a],i)}(i,r)}
      ${vt(s,t.notes?.[s.sequence])}
    `:z`<p>No readings available.</p>`}history({ring_enabled:e,ring_minutes:t},i){const r=Number(this.lookback),a=null===this.lookback||this.lookback&&(!Number.isInteger(r)||r<1||r>60);return z`
      <p>Memory only · 32 MB</p>
      <label>Buffer duration
        <select .value=${_e(String(t))} ?disabled=${!!this.pending}
          @change=${e=>this.command("configure",{ring_minutes:Number(e.target.value)})}>
          ${[5,15,30,60].map(e=>z`
            <option value=${e} ?selected=${e===t}>${e} min</option>`)}
        </select>
      </label>
      <button ?disabled=${!!this.pending} @click=${()=>this.command("configure",{ring_enabled:!e})}>
        ${e?"Disable and clear ring buffer":"Enable ring buffer"}
      </button>
      ${e?z`
        <p>${nt(i.ring_coverage_seconds)} available of ${t} min
          ${i.ring_memory_limited?" · Limited by 32 MB budget":j}</p>
        <label>Lookback in minutes
          <input type="number" inputmode="numeric" min="1" max="60" placeholder="All" .value=${_e(this.lookback??"")} ?disabled=${!!this.pending}
            @input=${e=>{this.lookback=e.target.validity?.badInput?null:e.target.value,this.requestUpdate()}}>
        </label>
        ${a?z`<p role="alert">Choose 1 to 60 whole minutes or leave blank for all history.</p>`:j}
        <button class="record-action" ?disabled=${!!this.pending||a}
          @click=${()=>!a&&this.command("save",r?{lookback_minutes:r}:{})}>Save Recent History</button>
      `:j}
    `}marker(){return z`
      <label>Private note (optional)
        <input type="text" maxlength="500" autocomplete="off" ?disabled=${!!this.pending}
          .value=${_e(this.note??"")} @input=${e=>{this.note=e.target.value}}>
      </label>
      <p>Do not enter credentials or identifiers.</p>
      <button class="record-action record-marker" ?disabled=${!!this.pending}
        @click=${()=>this.command("mark",this.note?{comment:this.note}:{})}>Mark Event</button>
    `}numberOption(e,t,i,r,a){return z`
      <label>${i} (${r}–${a})
        <input type="number" inputmode="numeric" min=${r} max=${a}
          .value=${String(e[t])} ?disabled=${!!this.pending}
          @change=${s=>{const n=""===s.target.value?NaN:Number(s.target.value);if(s.target.value=e[t],Number.isInteger(n)&&n>=r&&n<=a)return this.command("configure",{[t]:n});this.error=`Choose a whole number from ${r} to ${a} for ${i}.`,this.requestUpdate()}}>
      </label>
    `}automatic(e){const{automatic_enabled:t,before_minutes:i,ring_minutes:r,ring_enabled:a}=e;if(null==t)return j;const s=i>0&&(!a||r<i),n=[5,15,30,60].find(e=>e>=i),o=s?{ring_enabled:!0,ring_minutes:n}:{},l=t?"Disarm automatic recording":s?`Enable ${n} min ring and arm`:"Arm automatic recording";return z`
      <details class="fold" data-fold="automatic" ?open=${this.folds.automatic}>
        <summary><ha-icon icon="mdi:lightning-bolt-outline"></ha-icon>Automatic recording
          <span>${t?"Armed":"Off"}</span>
        </summary>
        <p>Changes apply to all cards. Use zero minutes before an incident to record without a ring.</p>
        ${this.numberOption(e,"before_minutes","Before incident (min)",0,60)}
        ${this.numberOption(e,"after_minutes","After incident (min)",0,30)}
        ${this.numberOption(e,"cooldown_minutes","Same-fault cooldown (min)",1,1440)}
        ${s?z`<p>Arming will enable a ${n} min ring in memory (up to 32 MB).</p>`:j}
        <button class="record-action" ?disabled=${!!this.pending}
          @click=${()=>this.command("configure",{automatic_enabled:!t,...o})}>${l}</button>
        <strong>Triggers · Rules v1</strong>
        ${Object.entries(et).map(([t,i])=>{const r="trigger_"+t;return z`<label>${i}
            <button role="switch" aria-label=${i} aria-checked=${e[r]} aria-pressed=${e[r]}
              ?disabled=${!!this.pending} @click=${()=>this.command("configure",{[r]:!e[r]})}>
              ${e[r]?"On":"Off"}</button>
          </label>`})}
      </details>
    `}retention(e){return z`
      <details class="fold" data-fold="storage" ?open=${this.folds.storage}>
        <summary><ha-icon icon="mdi:database-outline"></ha-icon>Recording storage limits
          <span>${e.storage_limit_mb} MB</span>
        </summary>
        <p>Changes apply to all cards immediately and can delete older unprotected recordings.</p>
        ${[["retention_days","Retention days",1,30],["storage_limit_mb","Storage limit (MB)",100,2e3],["recording_limit","Recording limit",1,100]].map(t=>this.numberOption(e,...t))}
      </details>
    `}management({session_id:e,protected:t}){const i=this.deleting===e,r=e=>{this.deleting=e,this.requestUpdate()},a=(e,t)=>z`
      <button ?disabled=${!!this.pending} @click=${t}>${e}</button>`;return z`
      <div class="record-presets">
        ${a(t?"Unprotect":"Protect Recording",()=>this.command(t?"unprotect":"protect",{session_id:e}))}
        ${i?z`
          <span>Permanently delete this recording?</span>
          ${a("Confirm deletion",()=>(r(null),this.command("delete",{session_id:e,confirm:!0})))}
          ${a("Cancel deletion",()=>r(null))}
        `:a("Delete recording",()=>r(e))}
      </div>
    `}inspector(e,t){return z`
      <button class="record-action" @click=${()=>{if(t.chart)return this.exports.close(e.session_id),t.chart=null,void this.requestUpdate();const i=new Ve(e.session_id,this.callWS,this.requestUpdate,this.exports,t=>this.detail?.chart===i&&this.notes(e.session_id,t,1));return t.chart=i,t.chart.load()}}>${t.chart?"Browse all rows":"Charts & findings"}</button>
      ${t.chart?t.chart.render(e,bt,st,ft):this.details(e.total_rows,t)}
    `}saved(e){const t=this.detail?.id===e.session_id,i={ring:e.truncated?"Recent history · Truncated":"Recent history",completed:"Completed",stopped:"Stopped early",interrupted:"Interrupted · Partial",error:"Recording error"};return z`
      <article>
        <div class="record-title">
          <strong>${st(e.started_at)}</strong>
          <button aria-expanded=${t} @click=${()=>{if(!t)return this.inspect(e.session_id);this.detail.chart&&this.exports.close(e.session_id),this.detail=null,this.requestUpdate()}}>${t?"Close":"Inspect"}</button>
        </div>
        <div>${i[e.reason]} · ${nt(e.duration_seconds)} · ${ot(e.size_bytes)}</div>
        ${e.ended_at?z`<div>Until ${st(e.ended_at)}</div>`:j}
        <div>${rt[e.profile]} · ${e.protected?"Protected":"Unprotected"}</div>
        ${_t(e)}
        ${this.management(e)}
        ${t&&this.detail.chart?j:this.exports.render(e,bt,st)}
        <div class="record-stats">${bt(e)}</div>
        ${t?this.inspector(e,this.detail):j}
      </article>
    `}render(){if(!this.state)return z`<p>Recording status unavailable</p>`;const{status:e,settings:t,recordings:i}=this.state,{last_error:r,last_error_code:a}=e,s=null!=this.invalidDuration?"Choose a whole number of minutes from 15 to 1440.":this.error||Qe.get(a)||(a||r)&&"Recording failed.";return z`
      <section class="recording">
        <div class="record-panel">
          ${e.active?this.active(e):this.idle(t)}
          ${e.active||t.ring_enabled?this.marker():j}
        </div>
        ${s?z`<p role="alert">${s}</p>`:j}
        <details class="fold" data-fold="recent" ?open=${this.folds.recent}>
          <summary><ha-icon icon="mdi:history"></ha-icon>Recent history
            <span>${t.ring_enabled?nt(e.ring_coverage_seconds):"Off"}</span>
          </summary>
          ${this.history(t,e)}
        </details>
        <details class="fold" data-fold="saved" ?open=${this.folds.saved}>
          <summary><ha-icon icon="mdi:folder-outline"></ha-icon>Saved recordings
            <span>${i.length} · ${ot(e.storage_bytes)}</span>
          </summary>
          ${i.length?i.map(e=>this.saved(e)):z`<p>No saved recordings</p>`}
        </details>
        ${this.automatic(t)}
        ${this.retention(t)}
      </section>
    `}}const yt="settings",wt=new Set([yt,"overview","plan","history","diagnostics"]);function $t(e){if("string"!=typeof e)return yt;const t=e.trim().toLowerCase();return wt.has(t)?t:yt}const kt=36e5,St=e=>"number"==typeof e&&Number.isFinite(e),Ct=e=>"string"==typeof e&&/(?:Z|[+-]\d\d:\d\d)$/.test(e)?Date.parse(e):NaN,Pt=new Map;function At(e,t){const i=JSON.stringify([e,t]);if(!Pt.has(i)){const r=new Intl.DateTimeFormat(e,t);Pt.size>=32&&Pt.delete(Pt.keys().next().value),Pt.set(i,r)}return Pt.get(i)}function Mt(e,t){return Number(At("en-GB",{timeZone:t,hour:"2-digit",hourCycle:"h23"}).format(e))}function Tt(e,t){return At("en-GB",{timeZone:t,hour:"2-digit",minute:"2-digit",hourCycle:"h23",timeZoneName:"shortOffset"}).format(e)}function Dt(e=[]){return e.map(e=>({...e,start:Ct(e.start_time),end:Ct(e.end_time),price:St(e.price)?e.price:null}))}function Et(e,t,i,r,a){const s=[];let n=[];for(const i of e)(!St(i[t])||n.length&&n.at(-1).end!==i.start)&&(n.length&&s.push(n),n=[]),St(i[t])&&n.push(i);return n.length&&s.push(n),s.map(e=>{const s=e[0],n=e.at(-1),o=[[s.start,s[t]],...e.map(e=>[(e.start+e.end)/2,e[t]]),[n.end,n[t]]];return`M ${i(s.start)} ${a} L ${o.map(([e,t])=>`${i(e)} ${r(t)}`).join(" L ")} L ${i(n.end)} ${a} Z`})}class Rt extends Ke{constructor(e,t){super(async()=>{try{return function(e){if(!e?.usable)return{usable:!1,reason:e?.reason||"PV forecast unavailable"};try{if(At("en",{timeZone:e.time_zone}).format(),!e.time_zone||2!==e.days?.length||!Array.isArray(e.intervals))throw new Error;const t=e.days.map(e=>({...e,start:Ct(e.start),end:Ct(e.end)}));if(t.some(e=>!(/^\d{4}-\d{2}-\d{2}$/.test(e.date)&&Number.isFinite(e.start)&&e.end>e.start))||t[0].end!==t[1].start)throw new Error;const i=e.intervals.map(e=>({...e,start:Ct(e.start),end:Ct(e.end)})).filter(e=>Number.isFinite(e.start)&&e.end>e.start&&St(e.pv_estimate)&&e.pv_estimate>=0).map(e=>({...e,pv_estimate10:St(e.pv_estimate10)&&e.pv_estimate10>=0?e.pv_estimate10:null})).sort((e,t)=>e.start-t.start);if(!i.some(e=>e.end>t[0].start&&e.start<t[1].end))throw new Error;return{...e,usable:!0,days:t,intervals:i}}catch{return{usable:!1,reason:"Invalid PV forecast data"}}}(await e({type:"victron_charge_control/solar_forecast"}))}catch(e){return{usable:!1,reason:"unknown_command"===e?.code?"Restart Home Assistant to load PV forecast support, then refresh the dashboard":"PV forecast unavailable (check integration support and connection)"}}},t,6e4,{offline:{usable:!1,reason:"Home Assistant disconnected"}})}}const Ft="victron-charge-controller-card",Ot="victron-charge-controller-card-editor",Wt="victron_charge_control",Ht=/^[+-]?(?:\d+,\d*|,\d+)$/,Nt=["off","auto","manual","force_charge","force_discharge"],It={off:{icon:"mdi:power-off",label:"Off"},auto:{icon:"mdi:auto-fix",label:"Auto"},manual:{icon:"mdi:hand-back-right",label:"Manual"},force_charge:{icon:"mdi:battery-charging-high",label:"Force Charge"},force_discharge:{icon:"mdi:battery-arrow-down-outline",label:"Force Discharge"}},Ut={unavailable:{label:"Action unavailable"},blocked:{label:"Action blocked"},idle:{label:"Idle"},charge:{icon:"mdi:battery-charging",label:"Charging"},pv_charge:{icon:"mdi:solar-power-variant",label:"PV Charging"},discharge:{icon:"mdi:battery-arrow-down",label:"Discharging"}},qt=new Map([["gx_minimum_unavailable","GX minimum SOC unavailable"],["battery_soc_unavailable","battery SOC unavailable"],["import_limit_reached","grid import limit reached"],["grid_meter_unavailable","grid meter unavailable"]]),Bt={"Price unavailable":{label:"Price unavailable"},unavailable:{label:"Feed-in unavailable"},default:{label:"Default"},reduced:{label:"Reduced"}},zt={mW:.001,W:1,kW:1e3,MW:1e6,GW:1e9,TW:1e12},Lt=e=>"string"==typeof e&&""!==e.trim()&&Number.isFinite(Number(e)),Gt=e=>Number.isFinite(e)?`${Math.max(0,Math.floor(e))} s`:null;function jt(e){return!(!e.requires_manual_activation&&!e.resume_mode)&&e.required_unavailable?.length>0}function Vt(e,t){return Number.isFinite(t)?"dc_pv"===e?1===t?"On":"Off":"feed_in"===e&&-1===t?"Unlimited":"hold"===e&&-1===t?"Released":`${t} W`:"—"}const Xt="With SOC Recovery enabled in Auto or Manual and Charge Allowed on, the controller can request grid charging outside a Charge slot, even during Discharge. With a configured GX minimum of 20% and the default offsets, recovery starts at 18% or below and targets 21%, capped by Max SOC.",Yt="Editing this template leaves the applied hours in place until the plan is reapplied. Check the Auto tab for the current schedule.",Kt="Resume previous Auto keeps your saved plan, including edits or an empty schedule. A pending tariff change can trigger a new plan. Selecting Auto recalculates from available prices.",Zt=["Under Replan Hours, the default for Recalculation Hours is 18:00 in the Home Assistant time zone. Remove all hours to disable timed updates.","At each selected hour, Auto recalculates from available prices. Manual clears regular Charge and Discharge slots, keeps unexpired manual PV Charge slots and reapplies the active fixed plan."],Jt={diagnostics:[{heading:"Timed recordings",items:["Administrators share one recorder per integration. Duration and profile changes apply to the next recording.","Home Assistant keeps recording when you close the dashboard, switch to Off or lose the GX connection. Stop & Save finishes early.","Expand Saved recordings and choose Inspect, then Charts & findings to review a recording. The shared UTC cursor avoids ambiguous local times.","Set start and Set end narrow the timeline at the cursor. Export this range opens a fresh Support preview form.","Charts preserve extremes. A dash means a signal is unavailable. A marker count groups nearby events of one kind. Use Previous row and Next row for the originals.","Samples include unavailable readings. A gap means rows or events were lost. Positive grid and battery power mean import and charging respectively."]}],overview:[{heading:"Mode and permissions",items:["Select Off, Auto, Manual, Force Charge or Force Discharge. The question mark beside Mode explains each mode.","Charge Allowed and Discharge Allowed govern scheduled grid charging and discharging in Auto and Manual. You can change either switch during a Force mode, and its latest value applies when you return to Auto or Manual. Click a switch name for details.",Xt,"Use Settings to adjust powers, battery limits, price thresholds and schedules."]},{heading:"Grid setpoint calculation",items:["Grid Setpoint shows the current target after limits. Select the underlined title to see how the controller calculated it."]}],settings:[{heading:"Find help",items:["Click any underlined setting name to read what it does and see an example. The question marks beside Mode and the schedule buttons explain those choices.","Example: click Relative beside the switch to learn how a price difference changes the times Auto selects."]},{heading:"Change a setting",items:["Press and hold a slider knob to unlock it, then move it and release to save. With the keyboard, use the arrows to preview, Enter to save or Escape to cancel. Its help dialog shows the smallest value, largest value and step size.","Example: Charge Duration moves in 0.25-hour steps. A value of 1.5 h means 1 hour and 30 minutes.","Use Import price formula and Export price formula to set tariffs in ct/kWh. Clear a field to use that direction’s sensor price. Press Enter or leave the field to save.","Choose a mode to decide when the controller runs. Auto chooses times by price and Manual follows your choices in the Plan card. Both use the permission switches for scheduled Charge and Discharge. Battery level limits apply in every active mode."]},{heading:"Understand the numbers",items:["SOC means battery level: 50% is half full. PV means solar power. W and kW measure power; 1000 W is 1 kW. Prices are in cents per kilowatt-hour, written ct/kWh.","For grid power targets, positive numbers mean import and negative numbers mean export. Example: −1000 W asks to send 1 kW to the grid. A target is what the controller asks for; actual power can differ."]},{heading:"Choose daily hours",items:["Click an hour to select it, or click it again to remove it. These choices repeat each day in the Home Assistant time zone.","Example: selecting 18 under blocked Charging hours stops Auto from choosing grid charging between 18:00 and 19:00. A manual choice, fixed plan or Force Charge can still use that hour.",...Zt]}],plan:[{heading:"Reading the chart",items:["Select Legend at the right of Today to see the colors, patterns and lines for both days.","With a price formula configured, Price shows aligned Import · Charging and Export · Discharging plots for each day. Each direction uses its own ct/kWh scale across both days and highlights its matching scheduled actions. Without a formula, all actions appear on one price plot.","Hover, tap or keyboard-focus a time slot to see interval prices. In the two-plot view either plot shows both directional prices and the planned action. The full day fits the card width. Hour blocks contain one hourly bar or four separate 15-minute columns.","Times use the Home Assistant time zone; tooltip and picker UTC offsets distinguish repeated times when daylight saving ends."]},{heading:"Price cutoffs",items:["With Relative Auto Mode off (the default), lines show the absolute price thresholds. With it on, Charge cutoff = maximum reference price minus Charge Price Delta; Discharge cutoff = minimum reference price plus Discharge Price Delta. Deltas are signed ct/kWh. Charge and Discharge Durations limit the selected periods; charging wins overlaps. Permissions and SOC protection still apply.","Both days use the same current/future reference prices from Charge Plan, including tomorrow or later and prices excluded by blocks or PV Charge. Prices set the padded scale for each plot across both days. A cutoff line appears anywhere within those limits, including at the endpoints. Hold a cutoff line to drag it. In relative mode this edits the corresponding delta.","Lines reflect current selection cutoffs. Reference prices can refresh without changing the saved schedule. In Auto, Recalculate, Recalculation Hours and changes to Relative Auto Mode use the available prices. Restoring the switch after restart preserves the schedule."]},{heading:"PV forecast requirements",items:["Install and configure the Solcast PV Solar Forecast integration in Home Assistant with your Solcast API key and rooftop sites. It must be loaded and have downloaded forecast data.","In Settings > Devices & services > Victron Charge Control > Configure, enable Use Solcast forecast (enabled by default). Solcast is discovered automatically; no API key or forecast entity selection is needed in Victron Charge Control, and detailed forecast attributes can stay disabled.","The forecast must cover now through the end of tomorrow, and its source update must be no more than 36 hours old. If the toggle is disabled, read the message below it and check Solar Forecast Status in the integration diagnostics. Check Solcast configuration and updates if data is missing or stale."]},{heading:"Using the PV forecast view",items:["On the automatic Plan page, use the Price / PV forecast toggle below Charge Allowed and Discharge Allowed to switch views. Today and Tomorrow use the Home Assistant time zone.","The light-yellow area shows the central Solcast estimate (pv_estimate). The yellow area shows the lower, 10th-percentile estimate (pv_estimate10), not 10% of the central value. Both show power in kW on the right axis; the areas overlap and are not added together.","Price interval bars show all scheduled actions, with blocked-hour hatching and muted past hours. The current price period has a dashed outline and highlighted label. Bars and forecast curves share the same zero line, with negative prices below it. Price thresholds are shown only in Price view.","Each title shows PV 10% and PV energy in kWh, calculated from the available forecast intervals for that day. These are forecast totals, not measured production; missing intervals are not counted as zero. A missing day or missing lower estimates is shown as unavailable.","Hover, tap or keyboard-focus a time slot to see its time, price and PV estimates in the top-left tooltip. Half-hour forecasts are preserved, and missing values remain gaps. Prices can be unavailable while the PV forecast is still shown.","Right-click or hold a current or future priced period to change its action, or focus its time slot and press Enter or Space. Periods without prices are read-only. The view returns to Price if the forecast becomes unusable. Switching views does not enable PV charging or alter charging permissions.","Forecast data is read from the integration cache every minute while this page is open. This does not request a Solcast refresh or change the charging schedule."]},{heading:"Charging modes",items:[[{text:"Charge",bold:!0},{text:" requests grid import at Charge Power. With Battery Power Control active, Charge Power targets battery charging watts. In Auto and Manual, scheduled Charge needs Charge Allowed. Max SOC and SOC Hysteresis also apply to forced charging."}],Xt,[{text:"Discharge",bold:!0},{text:" exports battery power plus the optional 15-minute averaged solar surplus until Min SOC is reached. With Battery Power Control active during full discharge, Discharge Power targets battery watts and feedback replaces solar-surplus and Grid Consumer offsets. At Min SOC it switches to surplus-only export; at Min SOC minus SOC Hysteresis (at least 0%) it stops and applies the Idle Setpoint without the action confirmation delay. Surplus-only resumes at Min SOC, and full discharge resumes strictly above Min SOC plus SOC Hysteresis. Averaged surplus can exceed available solar power and temporarily draw from the battery. After restart, discharge starts stopped below Min SOC, surplus-only through the upper threshold, and full above it. Without a surplus sensor, discharge stops at Min SOC and resumes above the upper threshold. With zero hysteresis, discharge stops at or below Min SOC and runs at full power above it. Stopping does not disable other battery flows managed by Victron."}],[{text:"PV Charge",bold:!0},{text:" charges the battery from solar surplus; an enabled Grid Consumer offset can also request grid import. It runs independently of the Charge Allowed switch and of blocked charging hours, and requires the optional solar surplus sensor to be configured."}],[{text:"PV Charging Battery Share",bold:!0},{text:" (Settings card) splits the surplus between the battery and grid export during PV charge hours."}],"In Auto and Manual, when no slot or recovery calls for action, the controller uses Idle Setpoint, normally 0 W. Grid Consumer can add the load left after solar surplus."]},{heading:"Override price intervals",items:[[{text:"Tap an hour",bold:!0},{text:" in Price or PV forecast to show its information. Press and hold or right-click to open the action picker. Keyboard users can focus an hour and press Enter or Space."}],"All available intervals in that hour start selected. Deselect any quarters, then choose Idle, Charge, Discharge or PV Charge to override only the selection. Past intervals and missing prices are disabled. Hourly feeds retain one whole-hour choice.","An edit for one date changes the selected intervals immediately, even during a fixed hour. It leaves the template unchanged. Applying the fixed plan again can override your edit."]},{heading:"Recurring blocks",items:["Daily blocks in Settings limit what Auto selects by price. An explicit slot, a fixed plan or a Force mode can still use a blocked hour."]},{heading:"Fixed plans",items:["Open a saved tab or press + and choose daily hours. Press Inactive to apply the plan to today and tomorrow. Its hours replace overlapping choices. Only one plan can be active.",Yt,"In Auto, Recalculate rebuilds the schedule from available prices and reapplies the plan. In Manual, deactivate and reactivate it to apply edits before the next timed update.","Press Active to deactivate the plan. This reveals the underlying schedule. In Auto, the controller can then recalculate from available prices.",...Zt]}],history:[{heading:"What it shows",items:["Aggregated cost and energy statistics for the selected period.","Import cost uses the Import price formula and export revenue uses the Export price formula. A blank formula uses that direction’s sensor price. Rate changes apply going forward."]},{heading:"Navigation",items:["Switch period with Day / Week / Month / Year.","Use the arrow buttons to step through time."]}]},Qt="Turning Feed-in Control off stops price-based changes. A reduced limit of 0 W can remain on the GX. In Overview, open GX status and check the Observed value for Maximum feed-in.",ei={target_setpoint:["Positive values request grid import and negative values request export. Actual grid power can differ.","If a limit changes the target, the original value appears in parentheses."],price_formulas:["Import and Export price formulas set the effective prices in ct/kWh for planning and History. Feed-in control uses the effective export price.","Use price for the market price. For example, (price + 10) * 1.21 adds a fee and tax. Use +, -, *, / and parentheses.","Enter a number such as 25 for a fixed rate, 0 for a free rate, or clear the field to use the market price for that direction."],control_mode:[{heading:"Off",items:["Stops refreshing active GX targets. Monitoring and planning continue. Victron can still use the battery.","Example: after a safety stop, resolve the fault and wait for cleanup. An administrator can then choose Clear stop to Off. Select a mode separately to restart control.","After migration, an administrator can resume the previous mode once. Force modes require confirmation to resume.",Kt]},{heading:"Auto",items:["Chooses charging and discharging times from the available electricity prices. Absolute mode uses fixed price limits; Relative mode uses price differences. Both use Charge and Discharge Durations.","Example: set Charge Price Threshold to 10 ct/kWh and Charge Duration to 2 h. Auto chooses up to 2 hours of the cheapest available times at 10 ct/kWh or less.","Blocked hours are skipped. Your fixed plan or changes in the Plan card can replace the automatic choices. Charge Allowed, Discharge Allowed and battery level limits still apply."]},{heading:"Manual",items:["Follows the saved schedule, including your choices in the Plan card and any active fixed plan.","Example: choose Charge from 01:00 to 02:00 in the Plan card. Manual follows that choice if charging is allowed and the battery is below its limit."]},{heading:"Daily updates",items:Zt},{heading:"Protective charging",items:[Xt]},{heading:"Force Charge",items:["Requests charging now at Charge Power, even with Charge Allowed off.","Example: use this when you want to charge before a trip, even if the current hour is blocked for automatic charging.","Max SOC, SOC Hysteresis and grid power limits still apply. Force Charge stays selected until you change the mode or the safety watchdog switches to Off because required battery SOC or grid setpoint data is missing or invalid."]},{heading:"Force Discharge",items:["Requests discharging now, even with Discharge Allowed off.","Example: use this to request discharge during an hour that Auto did not select.","Min SOC, SOC Hysteresis and export limits still apply. At Min SOC, only spare solar power may be exported if a solar surplus sensor is configured. Force Discharge stays selected until you change the mode or the safety watchdog switches to Off because required battery SOC or grid setpoint data is missing or invalid."]}],absolute_auto_mode:["Absolute is the default Auto setting, with the switch to the left. You set fixed price limits and how much time Auto may choose for charging and discharging.","Example: set Charge Price Threshold to 10 ct/kWh and Charge Duration to 2 h. Auto chooses up to 2 hours of the cheapest available periods at 10 ct/kWh or less. A price of exactly 10 is included.","For discharge, Auto chooses the highest prices at or above Discharge Price Threshold, up to Discharge Duration. Example: a threshold of 20 ct/kWh and duration of 1 h allows up to 1 hour at 20 ct/kWh or more.","Auto uses available prices from now onward, which can include more than one day. It selects whole price periods without going over each duration. A duration of 0 h selects no periods for that action. If both rules select the same period, discharge wins.","Blocked hours and PV Charge periods are skipped. Your fixed plan and choices in the Plan card can replace automatic choices. Charge Allowed, Discharge Allowed and battery level limits still apply.","Charge and Discharge Durations also apply in Relative mode. The saved price values now mean fixed limits, so check them after switching. Changing the switch rebuilds the schedule only in Auto. After a restart, the saved mode and schedule return without rebuilding the schedule."],relative_auto_mode:["Relative is the Auto setting with the switch to the right. It compares each price with the highest and lowest available prices. You set a price delta, meaning a price difference in ct/kWh, instead of a fixed price limit.","Example: the highest price is 30 ct/kWh and Charge Price Delta is 10. Auto can charge at 20 ct/kWh or less: 30 − 10 = 20. If the lowest price is 5 and Discharge Price Delta is 10, it can discharge at 15 or more: 5 + 10 = 15.","Relative mode uses all available prices from now onward, including tomorrow or later. It finds the highest and lowest prices before skipping blocked hours and PV Charge times. Auto chooses the cheapest qualifying charge periods and most expensive qualifying discharge periods up to their separate durations. If both select a period, charging wins and discharge does not refill that time.","A delta can be zero or negative. With a highest price of 30, a charge delta of −5 allows prices up to 35. The same saved price values are used in both modes, so check them after switching.","Example: with Charge Duration at 1 h, up to four qualifying 15-minute periods can be selected; 0 h selects none. Whole price periods are never split to fit. Permission switches, battery level limits, blocked hours, PV Charge times and your fixed plan still matter.","You can change this switch in any mode, but it only rebuilds the schedule in Auto. After a restart, the saved mode and schedule return without rebuilding the schedule. New prices can move the chart lines without changing the plan. Use Recalculate, Recalculation Hours or an Auto setting change to rebuild it."],grid_consumer:["Adds power for a measured load, such as an EV charger, to the grid power target. Spare solar power is used first; only the part not covered by solar is added.","Example: your EV uses 3000 W and there is 2000 W of spare solar power. The controller adds 1000 W to the grid target. Without spare solar, it adds all 3000 W. A 3000 W charge target would then become 6000 W, or 5000 W if Max Grid Setpoint is 5000 W.","It works in Auto, Manual, Force Charge and Force Discharge, including times when the action is Idle or PV Charge. Off stops requesting this extra power. Grid and reduced feed-in limits still apply. Active Battery Power Control already accounts for this load, so the extra power is not added twice.","This does not guarantee that the load uses only grid or solar power. The battery can still discharge. For example, a −2000 W discharge target plus a 3000 W load gives a +1000 W grid target before limits.","Choose Grid consumer power sensor in Settings → Devices & services → Victron Charge Control → Configure. It must measure a load already included in the consumption measured by your Victron system, in W or kW. For several loads, use one sensor that adds their power together. The switch starts off and keeps your choice after a restart.","After the first change, the controller waits 5 seconds and then uses the latest readings. More changes do not restart that wait. This also applies when enabling the switch, restarting or recovering from missing data. Very small target changes can still be ignored by the normal power-change limit.","Turning this switch off, choosing Off mode or losing the load reading removes the extra power without the 5-second wait. A missing load reading adds nothing; a missing solar reading means the full load is added. You can still turn the switch off when its sensor is unavailable."],battery_power_control:["Uses the measured battery power to adjust the grid target. Charge Power becomes the power you want going into the battery. Discharge Power becomes the power you want coming out of it. It also works in Force modes.","Example: Charge Power is 3000 W, the grid target is 3000 W, but only 2000 W reaches the battery. The controller asks for 1000 W more from the grid, making the new target 4000 W. Grid and device limits can reduce that request.","The controller reads battery power directly from the GX in watts, positive when charging and negative when discharging. You can rename or disable the Home Assistant sensor without affecting feedback. The switch starts off and keeps your choice after a restart.","Select GX grid power or an external meter measuring net power across all controlled phases to use paired feedback in Force Charge and full Force Discharge. With Measured Grid Import Limit on, scheduled charging and SOC recovery also use paired feedback. Import is positive and export is negative. With this meter the grid target is measured grid power plus desired battery power minus measured battery power. The grid and battery report timestamps must be at most 12 seconds apart.","Household loads and solar power are already included in the measured result. While this control is active, it replaces the separate solar surplus and Grid Consumer adjustments. PV Charge, solar-only discharge near Min SOC, Idle and Off keep their usual behavior.","Battery feedback starts when settled readings are ready. It uses each new reading once and waits 5 seconds after changing the grid target before adjusting again. If a reading is invalid, unavailable or older than 120 seconds, battery feedback falls back. With Measured Grid Import Limit on, the grid meter continues to limit charging while battery feedback is unavailable. Grid charging pauses if the meter is unavailable.","Use a sensor that updates promptly. A sensor that repeatedly sends an old measurement can look fresh. Delayed readings can make the requested power rise and fall repeatedly. You can turn the switch off during a sensor outage. Battery level limits, grid limits and reduced feed-in limits still apply; the battery may not reach the requested power."],charge_allowed:["Allows scheduled grid charging in Auto and Manual. You can change it in any mode, and Force Charge works with it off.",Xt,"Example: turn Charge Allowed off while Force Charge is running. Forced charging continues as long as battery limits allow it. If you switch back to Manual during a planned 02:00 Charge period, the controller skips that period while Charge Allowed is off.","PV Charge can still use spare solar power, and Grid Consumer can still request grid import during Idle or PV Charge. Max SOC still limits both grid charging and PV Charge."],discharge_allowed:["Allows scheduled discharge in Auto and Manual, including solar-only export near Min SOC during a Discharge period. You can change it in any mode, and Force Discharge works with it off.","SOC Recovery can take priority over a Discharge slot when Charge Allowed is on. See Mode for the start and target levels.","Example: turn Discharge Allowed off while Force Discharge is running. Forced discharge continues as long as battery limits allow it. If you switch back to Auto during a planned 18:00 Discharge period, the controller skips that period while Discharge Allowed is off.","Export during PV Charge and battery use controlled separately by Victron operate independently of this switch."],disable_discharge:["Uses the GX maximum discharge power override to stop battery discharge during regular Charge periods and Force Charge. The controller writes a limit of 0 W every 5 seconds. PV Charge is not included.","Example: 01:00–02:00 is a Charge period. The 0 W discharge limit stays in place for that period even if the battery reaches Max SOC, Charge Power is 0 W or Charge Allowed is off.","When the charging period ends, you turn this switch off, you choose Off mode, or the watchdog safety check stops control, the controller requests release by writing −1 W, meaning unlimited, when it can safely do so. It does not put back the previous limit.","This switch starts off and keeps your choice after a restart. The GX must support the temporary override. You can turn the switch off during an outage.","Failed writes are logged and retried when safe. If another controller may be active, check Home Assistant Repairs. An unfinished release is remembered after a restart or configuration change. A normal shutdown tries to release the limit. A crash or outage can leave the 0 W limit on the device until communication returns and the release succeeds."],charge_power:["Sets the grid import target during Charge, in watts. With Battery Power Control active, it sets the desired battery charging power instead. 1000 W is 1 kW.","Example: without Battery Power Control or Grid Consumer, a 3000 W setting requests 3000 W from the grid. If your home uses 1000 W and there is no solar power, about 2000 W may be left for the battery.","With Battery Power Control, a 3000 W setting asks for 3000 W into the battery and adjusts the grid request to try to reach it. If battery readings fail, normal grid control returns. Max Grid Setpoint and device limits can reduce power. Battery level limits apply to all charging requests, and scheduled grid charging requires Charge Allowed."],discharge_power:["Sets the battery part of the discharge request, in watts. Normally, the controller adds spare solar power, averaged over 15 minutes, to work out the requested grid export.","Example: Discharge Power is 2000 W and average spare solar power is 1000 W. The controller requests 3000 W of export, shown as a −3000 W grid target, before other adjustments and limits.","With Battery Power Control active, 2000 W means the desired power coming out of the battery. Battery readings replace the separate solar and Grid Consumer adjustments. If readings fail, normal grid control returns.","Min Grid Setpoint and Reduced Max Feed-in can limit export. At Min SOC, the battery part of the request is removed and only spare solar power may be exported. Without a solar surplus sensor, discharge stops at Min SOC. Battery Power Control does not change this solar-only behavior."],pv_charging_battery_share:["Chooses how much spare solar power to keep for the battery during a PV Charge period. At 0%, the target exports the average spare solar power. At 100%, it uses Idle Setpoint, normally 0 W, to keep the power for the battery.","Example: with 2000 W of average spare solar power, Idle Setpoint at 0 W and no Grid Consumer adjustment, 50% requests 1000 W of export and leaves about 1000 W for charging.","You need a solar surplus sensor and a PV Charge period in the plan. This setting works even with Charge Allowed off or the hour blocked for grid charging. Max SOC and grid/export limits still apply. A different Idle Setpoint changes the split; actual battery power also depends on your system."],min_soc:["SOC means battery level, as a percentage. Min SOC is where the controller stops requesting full battery discharge. With a solar surplus sensor, it can continue exporting spare solar power.","Example: Min SOC is 20% and SOC Hysteresis is 2 percentage points. Full discharge changes to solar-only export at 20%. That export stops at 18% and can return at 20%. Full discharge can return only above 22%, not at 22%.","Without a solar surplus sensor, discharge stops at 20% and can return only above 22% in this example. With a zero buffer, discharge stops at or below Min SOC and can run fully above it. The lower stop level is never below 0%.","Spare solar power uses a 15-minute average. If sunlight drops, the battery may briefly supply some of that export. Stopping means using Idle Setpoint; it does not stop battery use controlled separately by Victron. See SOC Hysteresis for behavior after a restart."],max_soc:["SOC means battery level, as a percentage. At Max SOC or above, the controller stops requesting grid charging and PV Charge and uses Idle Setpoint instead. This also applies to Force Charge.","Example: Max SOC is 90% and SOC Hysteresis is 2 percentage points. Charging stops at 90%. It can start again only below 88%, not at 88%.","Other charging controlled by Victron can still happen. This setting limits this controller’s requests; it is not a guaranteed maximum battery level."],soc_hysteresis:["Adds a buffer around the battery level limits so charging and discharging do not keep switching on and off. The value is in percentage points of battery level.","Example: Max SOC is 90% and the buffer is 2. Charging stops at 90% and can restart only below 88%. With Min SOC at 20%, full discharge changes to solar-only export at 20% and can restart only above 22%.","With a solar surplus sensor, solar-only export stops at Min SOC minus the buffer, never below 0%. It can restart at Min SOC. In the example, it stops at 18% and restarts at 20%. Without that sensor, discharge stops at 20% and waits until the level is above 22%.","After a restart, discharge starts stopped below Min SOC. With a solar surplus sensor, it starts in solar-only mode from Min SOC through Min SOC plus the buffer, including the upper value. Full discharge starts only above that upper value. Without the sensor, it stays stopped until above the upper value.","With a buffer of 0, discharge stops at or below Min SOC and can run fully above it. Charging stops at Max SOC and can restart below Max SOC. These SOC rules apply to both scheduled and forced actions."],idle_setpoint:["Sets the permanent GX fallback and the target when an active mode is Idle, for example outside planned times or at a battery level limit. Positive watts mean grid import and negative watts mean export. Zero aims for no net grid flow.","Example: 100 W asks to import 100 W from the grid while Idle. A value of −100 W asks to export 100 W. This does not disconnect the battery.","In active modes, Grid Consumer can add power for a load, and Min / Max Grid Setpoint limit the result. It is also the target used at 100% PV Charging Battery Share, so changing it affects PV Charge."],min_grid_setpoint:["Sets the lowest grid power target during active control. A negative number allows export. A more negative number allows more export.","Example: −3000 W allows a target of up to 3000 W of export. A request for −4000 W is limited to −3000 W. Setting 0 W prevents this controller from requesting a negative grid target.","Reduced Max Feed-in can further limit export during reduced feed-in. This is a limit on the requested target, not a guarantee of the power measured at the grid."],max_grid_setpoint:["Sets the highest grid power target during active control. A positive number allows import. This limit also applies during Idle and PV Charge in active modes.","Example: Charge Power requests 5000 W, but Max Grid Setpoint is 3000 W. The grid target is limited to 3000 W, even if Grid Consumer asks for more.","The controller keeps active targets between Min and Max Grid Setpoint. Actual grid power also depends on the Victron system, solar power and household loads."],measured_grid_import_limit:["The controller reads your grid meter. When your home uses more power, the controller can slow down or pause battery charging.","Choose a GX meter, the GX phase readings or an external Home Assistant sensor as the grid power source. Use Reconfigure to change this selection. Set Max Grid Setpoint to the most power you want to take from the grid, then turn on this switch.","For example, if the limit is 5000 W and your home uses 4000 W from the grid, that leaves up to 1000 W for the battery.","This works during scheduled charging, Force Charge and SOC recovery (when the battery level is too low).","Grid charging pauses if the reading is missing, invalid or more than 2 minutes old. When using GX phase readings, every selected phase must report.","Your home can still draw more than the limit if appliances use more power or the inverter needs time to respond."],cheapest_hours_auto_charge:["In Absolute mode, sets the total time Auto may choose for grid charging. It chooses the cheapest available periods at or below Charge Price Threshold, from now onward. Those periods can be on different days.","Example: 1 h can select four 15-minute periods. A setting of 0.25 h means 15 minutes. If your price feed has only whole-hour periods, 0.25 h cannot select any of them. The controller never splits a price period to fit.","A value of 0 h selects no automatic grid charging. Blocked charging hours and PV Charge periods are skipped. In Absolute mode, discharge wins if both rules select the same period, so the final charging time may be shorter. Changing this setting in Auto rebuilds the schedule."],expensive_hours_auto_discharge:["In Absolute mode, sets the total time Auto may choose for discharging. It chooses the most expensive available periods at or above Discharge Price Threshold, from now onward. Those periods can be on different days.","Example: 1.5 h can select six 15-minute periods. With whole-hour prices, it can select only one hour, because it never splits a price period to fit the remaining 30 minutes.","A value of 0 h selects no automatic discharge. Blocked discharging hours and PV Charge periods are skipped. Changing this setting in Auto rebuilds the schedule. Discharge Allowed and battery level limits still decide whether discharge can run."],charge_price_threshold:["In Absolute mode, sets the highest import price Auto may choose for grid charging, in cents per kWh (ct/kWh). A price exactly at the limit is included.","Example: at 10 ct/kWh, prices of 8 and 10 can be selected; 12 cannot. Auto picks the cheapest matching periods, up to Charge Duration. Raising this limit allows more periods to match.","Changing it in Auto rebuilds the schedule. Force Charge and times you choose manually or through a fixed plan do not use this price test. The comparison includes your configured import price formula."],discharge_price_threshold:["In Absolute mode, sets the lowest export price Auto may choose for discharge, in cents per kWh (ct/kWh). A price exactly at the limit is included.","Example: at 20 ct/kWh, prices of 20 and 25 can be selected; 18 cannot. Auto picks the highest matching prices, up to Discharge Duration. Raising this limit makes fewer periods match.","Changing it in Auto rebuilds the schedule. This threshold applies when Auto chooses discharge periods by price. Scheduled discharge requires Discharge Allowed, and battery level limits apply in all modes."],grid_feed_in_control:["Changes the GX export limit based on the effective export price. Below Price Threshold it uses Reduced Max Feed-in. At the threshold or above, it uses Default Max Feed-in.","Example: set Price Threshold to 0 ct/kWh, Default Max Feed-in to 5000 W and Reduced Max Feed-in to 0 W. A price of −1 uses the 0 W limit. A price of exactly 0 uses the 5000 W limit.","During reduced feed-in, this also limits the controller’s Discharge and PV Charge export targets, and export requested by active Battery Power Control.","Price unavailable means the last confirmed restriction and any tighter GX limit still apply, even during cleanup after a restart. Without a verified GX limit the controller withholds export requests.",Qt],control_dc_coupled_feed_in:["Controls the GX setting that allows DC-connected solar power to feed into the grid. It turns that switch on at normal prices and off during reduced feed-in.","Example: with Price Threshold at 0 ct/kWh, a price of −1 turns the linked switch off. A price of 0 or more turns it on.","This requires Feed-in Control, an active mode and GX support. Price unavailable leaves the last confirmed setting in place. Turning this option off stops further changes."],grid_feed_in_price_threshold:["Sets the export price at which Feed-in Control changes between the normal and reduced export limits. Prices below this value use Reduced Max Feed-in. Prices equal to or above it use Default Max Feed-in.","Example: with a threshold of 2 ct/kWh, a price of 1.9 uses the reduced limit. A price of exactly 2 uses the default limit.","This only works while Feed-in Control is on. It also decides when the optional DC-coupled feed-in switch is turned on or off."],default_max_grid_feed_in:["Sets the normal export limit, in watts, sent to Victron while Feed-in Control is on and the price is at or above Price Threshold.","Example: 5000 W allows up to 5 kW of export through this limit. It does not tell the system to export 5 kW if that power is not available.",Qt],reduced_max_grid_feed_in:["Sets the export limit used when Feed-in Control is on and the price is below Price Threshold. A value of 0 W requests no export through this limit.","Example: with this limit at 1000 W, a Discharge or PV Charge target of −3000 W is reduced to −1000 W during low-price periods, before any tighter grid limit.","Min Grid Setpoint can restrict export further. This limit also applies to export requested by active Battery Power Control. It does not choose charging or discharging times."],blocked_charging_hours:["Choose hours that Auto should skip when selecting grid charging times. A selected hour is blocked every day, using the Home Assistant time zone. Click it again to remove the block.","Example: select 18 to stop Auto from choosing grid charging between 18:00 and 19:00 each day.","A time you choose yourself in the Plan card or an active fixed plan can still use that hour. Force Charge and PV Charge can use blocked hours. Scheduled grid charging requires Charge Allowed, and battery level limits apply in all modes."],blocked_discharging_hours:["Choose hours that Auto should skip when selecting discharge times. A selected hour is blocked every day, using the Home Assistant time zone. Click it again to remove the block.","Example: select 07 and 08 to stop Auto from choosing discharge between 07:00 and 09:00 each day.","A time you choose yourself in the Plan card or an active fixed plan can still use those hours. Force Discharge can use blocked hours. Scheduled discharge requires Discharge Allowed, and battery level limits apply in all modes."],replan_hours:[...Zt,"For example, select only 00 and 13 to refresh at 00:00 and 13:00 each day. Even with no hours selected, Recalculate and changes to Auto price thresholds can still rebuild the plan in Auto."],schedule_actions:[{heading:"Recalculate",items:["Builds a new Auto schedule from the available prices from now onward. Absolute mode uses fixed price limits; Relative mode uses price differences. Both use Charge and Discharge Durations. Auto mode and usable price data are required.","Example: tomorrow’s prices have arrived. Press Recalculate to include them in the plan.","It replaces your individual Charge and Discharge choices, keeps PV Charge periods, skips recurring blocked hours when choosing automatic times, and applies the active fixed plan again. It does not change the control mode."]},{heading:"Clear Schedule",items:["Removes planned Charge, Discharge and PV Charge times. It also clears both lists of recurring blocked hours.","Example: use it to remove your current plan and daily blocks. Saved fixed plans are kept. If one is active, its times are immediately added back, so the plan may not be empty.","It does not change the mode, permission switches or Recalculation Hours. Force Charge or Force Discharge can keep running. A later Auto update can fill the plan again. Use Off if you want this controller to stop following charging and discharging plans; Victron can still control battery power."]}]},ti={cheapest_hours_auto_charge:["Charge Duration limits the total grid charging time Auto may select in Relative mode. It chooses the cheapest periods that meet Charge Price Delta, from now onward across available current and future prices.","Example: with Charge Duration at 1 h, Auto can select four qualifying 15-minute periods, even if 3 hours qualify. It never splits a price period to fit; 0 h selects no automatic grid charging.","The same saved duration applies in Absolute mode. If both rules select a period, charging wins. Charge Allowed, battery level limits, blocked hours, PV Charge times and fixed plans still apply."],expensive_hours_auto_discharge:["Discharge Duration limits the total discharge time Auto may select in Relative mode. It chooses the most expensive periods that meet Discharge Price Delta, from now onward across available current and future prices.","Example: with Discharge Duration at 2 h, Auto can select eight qualifying 15-minute periods, even if 4 hours qualify. It never splits a price period to fit; 0 h selects no automatic discharge.","The same saved duration applies in Absolute mode. Charging wins overlapping selections without refilling discharge time. Discharge Allowed, battery level limits, blocked hours, PV Charge times and fixed plans still apply."],charge_price_threshold:["In Relative mode, Charge Price Delta is a price difference, in ct/kWh. Subtract it from the highest available price to find the highest price Auto may choose for charging. Prices exactly at that result are included.","Example: highest price 30, delta 10: 30 − 10 = 20 ct/kWh. Prices of 20 or less match. A delta of 0 allows prices up to 30. A negative delta of −5 allows prices up to 35.","The highest price comes from all available current and future periods, including tomorrow or later, before blocked hours and PV Charge times are skipped. Auto takes the cheapest qualifying periods up to Charge Duration; 0 h selects none. Charging wins if both selections include the same period.","Changing the delta in Auto rebuilds the schedule. Charge Allowed, battery level limits, blocked hours, PV Charge times and fixed plans still apply. Force Charge and times chosen manually do not use this price test."],discharge_price_threshold:["In Relative mode, Discharge Price Delta is a price difference, in ct/kWh. Add it to the lowest available price to find the lowest price Auto may choose for discharge. Prices exactly at that result are included.","Example: lowest price 5, delta 10: 5 + 10 = 15 ct/kWh. Prices of 15 or more match. A delta of 0 allows prices from 5 upward. A negative delta of −5 allows prices from 0 upward.","The lowest price comes from all available current and future periods, including tomorrow or later, before blocked hours and PV Charge times are skipped. Auto takes the most expensive qualifying periods up to Discharge Duration; 0 h selects none. Charging wins if both selections include the same period, without refilling discharge time.","Changing the delta in Auto rebuilds the schedule. Discharge Allowed, battery level limits, blocked hours, PV Charge times and fixed plans still apply. Force Discharge and times chosen manually do not use this price test."]},ii=Array.from({length:24},(e,t)=>t),ri=1e4,ai={day:{label:"Day",period:"hour",icon:"mdi:calendar-today"},week:{label:"Week",period:"day",icon:"mdi:calendar-week"},month:{label:"Month",period:"day",icon:"mdi:calendar-month"},year:{label:"Year",period:"month",icon:"mdi:calendar-range"}};class si extends le{static get properties(){return{hass:{type:Object,noAccessor:!0},config:{type:Object}}}constructor(){super(),this._sliderEdit=null,this._thresholdDrag=null,this._thresholdHoldTimer=null,this._onThresholdPointerMoveBound=this._onThresholdPointerMove.bind(this),this._onThresholdPointerUpBound=this._onThresholdPointerUp.bind(this),this._onThresholdTouchMoveBound=this._onThresholdTouchMove.bind(this),this._hourEdits={},this._pendingThresholds={},this._lastThresholdContext=null,this._costRange="day",this._costRangeOffsets={day:0,week:0,month:0,year:0},this._costMode="cost",this._costStatsState={status:"idle",key:null,points:[],error:null},this._tooltipBar=null,this._tooltipHideTimer=null,this._pickerBar=null,this._chartPeriods={},this._pickerApplying=!1,this._barHoldTimer=null,this._barHoldStart=null,this._barLongPressFired=!1,this._onPickerKeyDownBound=this._onPickerKeyDown.bind(this),this._helpOpen=!1,this._helpTopic=null,this._helpTrigger=null,this._onHelpKeyDownBound=this._onHelpKeyDown.bind(this),this._planPage="auto",this._fixedPlanNumber=null,this._pendingFixedPlanHours={},this._pendingActiveFixedPlan=void 0,this._pendingFixedPlanNames={},this._pendingPlanActions={},this._lastScheduleUpdateSeen=null,this._planNameEditing=!1,this._planNameDraft="",this._entityAliases={},this._lastServiceError=null,this._priceFormulaDrafts={},this._warnedMissingFixedPlans=!1,this._planChartMode="price",this._folds={},this._gxStatus=null,this._gxPoller=new Ke(()=>this._callWS({type:"victron_charge_control/gx_control_status"}),e=>{this._gxStatus="boolean"==typeof e?.connected?e:null,this.requestUpdate()},5e3,{expirePending:!0}),this._solarForecast={usable:!1,reason:"Loading PV forecast"},this._forecastPoller=new Rt(e=>this._callWS(e),e=>{this._solarForecast=e,e.usable||this._setPlanChartMode("price"),this.requestUpdate()}),this._onForecastVisibilityBound=()=>{document.hidden&&this._finishSlider(),this._syncPolling(),this._syncPlanTimers(),document.hidden||this.requestUpdate()}}get hass(){return this._hass}set hass(e){const t=this._integrationSnapshot,i=this._hassContext;this._hass?.connection===e?.connection&&!1!==e?.connected||(this._gxStatus=null,this._hourEdits={},this._finishSlider()),this._hass=e;const r=this._getIntegrationSnapshot(),a=[e?.connection,e?.connection?.connected,e?.connected,e?.config,e?.locale,e?.language],s=!t||t.prefix!==r.prefix||t.entities.size!==r.entities.size||[...r.entities].some(([e,i])=>t.entities.get(e)!==i);if(s&&(this._entityAliases={},this._thresholdDrag)){const{context:e,type:t,scale:{scaleMin:i,scaleMax:r,direction:a}}=this._thresholdDrag,s=this._priceChartData()?.plots.find(e=>e.direction===a);s?.scale?.scaleMin===i&&s?.scale?.scaleMax===r&&this._thresholdContextMatches(e,t)||this._finishThresholdDrag(!1)}this._sliderEdit&&!this._sliderCurrent(this._sliderEdit)&&this._finishSlider(),this._hassContext=a,("plan"!==this.config?.view||s||!i||a.some((e,t)=>e!==i[t]))&&this.requestUpdate()}_getIntegrationSnapshot(){const e=this.hass?.states,t=this.config?.entity_prefix??Wt;if(this._integrationSnapshot?.states===e&&this._integrationSnapshot?.prefix===t)return this._integrationSnapshot;const i=new RegExp(`^[^.]+\\..*${si._escapeRegExp(t)}_`),r=new Map;for(const t of Object.keys(e||{}))i.test(t)&&r.set(t,e[t]);return this._integrationSnapshot={states:e,prefix:t,entities:r}}connectedCallback(){super.connectedCallback(),document.addEventListener("visibilitychange",this._onForecastVisibilityBound),this._syncPolling(),this._syncPlanTimers(),this.requestUpdate()}willUpdate(){for(const e of this.renderRoot.querySelectorAll("details[data-fold]"))this._folds[e.dataset.fold]=e.open}updated(){this._syncPolling(),this._syncPlanTimers(),!1===this._sliderEdit?.input.isConnected&&this._finishSlider(),!1===this.isConnected&&(this._chartPeriods={}),!this._pickerBar||"plan"===this.config?.view&&"auto"===this._planPage||this._closePicker()}_syncPolling(){const e=this.isConnected&&!document.hidden&&!!this.hass,t=e&&"plan"===this.config?.view&&"auto"===this._planPage;this._forecastPoller.setActive(t,this.hass?.connection);const i=this.hass?.connection,r=e&&!1!==this.hass.connected&&!(!this.hass.callWS&&!i?.sendMessagePromise);r&&i===this._gxPoller.connection||(this._gxStatus=null),this._gxPoller.setActive(r,i);const a=r&&"diagnostics"===this.config?.view&&this._diagnosticsAdmin();a&&this._diagnostics?.poller.connection===i||(this._diagnostics?.stop(),this._diagnostics=null),a&&!this._diagnostics&&(this._diagnostics=new xt(e=>this._callWS(e),(...e)=>this.hass.callApi(...e),()=>this.requestUpdate(),i,(...e)=>this.hass.fetchWithAuth(...e),this._folds))}_syncPlanTimers(){const e=this.isConnected&&!document.hidden&&!!this.hass;if(e&&"plan"===this.config?.view?null==this._planRefreshTimer&&(this._planRefreshTimer=setTimeout(()=>{this._planRefreshTimer=null,this.requestUpdate()},6e4-Date.now()%6e4)):(clearTimeout(this._planRefreshTimer),this._planRefreshTimer=null),clearTimeout(this._pendingExpiryTimer),this._pendingExpiryTimer=null,!e)return;const t=[...Object.values(this._hourEdits).filter(e=>!e.saving),...Object.values(this._pendingFixedPlanNames),...Object.values(this._pendingFixedPlanHours).flatMap(Object.values),...Object.values(this._pendingPlanActions),this._pendingActiveFixedPlan].filter(Boolean);t.length&&(this._pendingExpiryTimer=setTimeout(()=>{this._pendingExpiryTimer=null,this._clearStalePendings(),this.requestUpdate()},Math.max(0,Math.min(...t.map(e=>e.ts+ri))-Date.now())))}disconnectedCallback(){super.disconnectedCallback(),this._finishSlider(),this._hourEdits={},this._forecastPoller.stop(),this._gxPoller.stop(),this.renderRoot?.querySelector?.(".message-dialog")?.close(),this.renderRoot?.querySelector?.(".plan-legend-dialog")?.close(),clearTimeout(this._serviceErrorTimer),this._serviceErrorTimer=null,this._diagnostics?.stop(),this._diagnostics=null,this._gxStatus=null,clearTimeout(this._planRefreshTimer),this._planRefreshTimer=null,clearTimeout(this._pendingExpiryTimer),this._pendingExpiryTimer=null,this._chartPeriods={},document.removeEventListener("visibilitychange",this._onForecastVisibilityBound),this._setPlanChartMode("price"),this._finishThresholdDrag(!1),this._tooltipHideTimer&&clearTimeout(this._tooltipHideTimer),this._closePicker(!1),this._barHoldTimer&&(clearTimeout(this._barHoldTimer),this._barHoldTimer=null),window.removeEventListener("keydown",this._onPickerKeyDownBound),this._closeHelp(!1)}setConfig(e){this._finishSlider(),this._hourEdits={},this._pickerBar&&this._closePicker(),this._entityAliases={},this._integrationSnapshot=null,this._priceFormulaDrafts={},this._chartPeriods={},this.config={entity_prefix:Wt,...e,view:$t(e.view)}}getCardSize(){return"overview"===this.config?.view?6:12}static getConfigElement(){return document.createElement(Ot)}static getStubConfig(){return{view:"settings"}}static _escapeRegExp(e){return e.replace(/[.*+?^${}()|[\]\\]/g,"\\$&")}_eid(e,t){const i=this.hass?.states,r=`${e}.${this.config.entity_prefix}_${t}`;return!i||i[r]?r:this._resolveSuffixedEntity(i,e,t,r)}_resolveSuffixedEntity(e,t,i,r){const a=this._entityAliases||={},s=a[r];if(void 0!==s){if(e[s])return s;delete a[r]}const n=si._escapeRegExp(`${this.config.entity_prefix}_${i}`),o=new RegExp(`^${t}\\.${n}(?:_\\d+)?$`),l=new RegExp(`^${t}\\..*${n}(?:_\\d+)?$`);let c=null;for(const e of this._getIntegrationSnapshot().entities.keys()){const t=o.test(e)?0:l.test(e)?1:null;null!==t&&((null===c||t<c.layer||t===c.layer&&(e.length<c.entityId.length||e.length===c.entityId.length&&e<c.entityId))&&(c={entityId:e,layer:t}))}return c?(a[r]=c.entityId,c.entityId):r}_state(e,t){return this.hass?.states?.[this._eid(e,t)]}_val(e,t){return this._state(e,t)?.state}_priceFormulaState(e){const t=this._val("text",e);return null==t||"unknown"===t||"unavailable"===t?null:t}async _savePriceFormula(e){const t=this._priceFormulaDrafts[e];if(!t||t.saving)return;t.saving=!0;let i=!1;const r="Could not save the price formula. Check the expression and try again.";if(null!==this._priceFormulaState(e)){const a=t.value.trim();i=await this._callService("text","set_value",{entity_id:this._eid("text",e),value:Ht.test(a)?a.replace(",","."):a},void 0,r)}this._priceFormulaDrafts[e]===t&&(i?delete this._priceFormulaDrafts[e]:this._priceFormulaDrafts[e]={value:t.value,error:r},this.requestUpdate())}_renderPriceFormulaField(e,t){const i=this._priceFormulaState(e),r=this._priceFormulaDrafts[e];return z`
      <label class="price-formula-field">
        <span>${t} (ct/kWh)</span>
        <input type="text" autocapitalize="off" spellcheck="false"
          .value=${_e(r?.value??i??"")}
          aria-invalid=${!!r?.error} aria-describedby=${r?.error?e:j}
          ?disabled=${null===i} placeholder=${null===i?"Unavailable":"Market price"}
          @input=${({target:t})=>{this._priceFormulaDrafts[e]={value:t.value},r?.error&&this.requestUpdate()}}
          @blur=${()=>this._savePriceFormula(e)}
          @keydown=${t=>{t.isComposing||("Enter"===t.key&&t.target.blur(),"Escape"===t.key&&(t.preventDefault(),delete this._priceFormulaDrafts[e],this.requestUpdate()))}}>
        ${r?.error?z`<small id=${e} role="alert">${r.error}</small>`:j}
      </label>`}_callService(e,t,i,r,a=`${e}.${t}`){let s;try{s=this.hass.callService(e,t,i,void 0,!1)}catch(e){s=Promise.reject(e)}return Promise.resolve(s).then(()=>!0).catch(()=>(this._lastServiceError={message:a,ts:Date.now()},r&&r(),this.requestUpdate(),!1))}_callWS(e){return this.hass?.callWS?this.hass.callWS(e):this.hass?.connection?.sendMessagePromise?this.hass.connection.sendMessagePromise(e):Promise.reject(new Error("Home Assistant WebSocket API is unavailable"))}_setNumber(e,t,i){this._callService("number","set_value",{entity_id:this._eid("number",e),value:Number(t)},i)}_changeSwitch(e,t){const i=t.checked,r=this._val("switch",e);if(t.checked="on"===r,!t.disabled&&"boolean"==typeof i&&["on","off"].includes(r)&&i!==t.checked&&!(i&&["battery_power_control","grid_consumer","measured_grid_import_limit"].includes(e)&&this._powerSource(e).disabled))return this._callService("switch",i?"turn_on":"turn_off",{entity_id:this._eid("switch",e)})}_gxReady(){const e=this._gxStatus;return!(this._modePending||!0!==e?.connected||e.migration_pending||e.blocker||e.cleanup?.length||e.conflicts?.length)}_canSelectMode(e){return Nt.includes(this._val("select","control_mode"))&&Nt.includes(e)&&("off"===e||this._gxReady()&&!1===this._gxStatus.latched&&!jt(this._gxStatus))}_confirmPreviousForce(e){return!e.startsWith("force_")||window.confirm(`Resume ${It[e].label}? This can start immediately, even outside the plan.`)}_selectMode(e){if(this._canSelectMode(e)&&(e!==this._gxStatus?.resume_mode||this._confirmPreviousForce(e)))return this._runModeAction("select","select_option",{entity_id:this._eid("select","control_mode"),option:e})}_canReleaseGxStop(e){return this.hass.user?.is_admin&&this._gxReady()&&"off"===this._gxStatus.mode&&this._gxStatus.latched&&!!e&&this._gxStatus.stop_id===e}_releaseGxStop(e){if(this._canReleaseGxStop(e))return this._runModeAction("victron_charge_control","release_gx_stop",{stop_id:e})}_canResumeGxMode(e){return this.hass.user?.is_admin&&this._gxReady()&&"off"===this._gxStatus.mode&&!1===this._gxStatus.latched&&!jt(this._gxStatus)&&this._gxStatus.resume_mode===e}_resumeGxMode(e){if(!this._canResumeGxMode(e)||!this._confirmPreviousForce(e))return;const t={mode:e};return e.startsWith("force_")&&(t.confirm_force=!0),this._runModeAction("victron_charge_control","resume_gx_mode",t)}async _runModeAction(e,t,i){return this._modePending=!0,this._lastServiceError=null,this.requestUpdate(),await this._callService(e,t,i,void 0,"Check the latest GX status and your permissions before trying again."),this._gxStatus=null,this._modePending=!1,this.requestUpdate(),this._gxPoller.refresh()}_pressButton(e){this._callService("button","press",{entity_id:this._eid("button",e)})}_setPlanHourAction(e,t,i){const r={hour:e,action:t};if(i&&(r.date=i),i){const a=`${i}:${e}`;return this._pendingPlanActions[a]={action:t,ts:Date.now()},this.requestUpdate(),this._callService("victron_charge_control","set_hour_action",r,()=>{delete this._pendingPlanActions[a]})}return this._callService("victron_charge_control","set_hour_action",r)}_clearStalePendings(){for(const[e,t]of Object.entries(this._hourEdits)){const i=this._hourState(e);(null===i||t.id!==this._eid("text",e)||!t.saving&&(i===t.value||!t.earlier.has(i)||Date.now()-t.ts>=ri))&&delete this._hourEdits[e]}const e=this._val("sensor","last_schedule_update");if(null===this._lastScheduleUpdateSeen)this._lastScheduleUpdateSeen=e;else if(e!==this._lastScheduleUpdateSeen)return this._lastScheduleUpdateSeen=e,this._pendingFixedPlanHours={},this._pendingActiveFixedPlan=void 0,this._pendingFixedPlanNames={},void(this._pendingPlanActions={});const t=Date.now();for(const[e,i]of Object.entries(this._pendingFixedPlanNames))t-i.ts>=ri&&delete this._pendingFixedPlanNames[e];for(const[e,i]of Object.entries(this._pendingFixedPlanHours)){for(const[e,r]of Object.entries(i))t-r.ts>=ri&&delete i[e];0===Object.keys(i).length&&delete this._pendingFixedPlanHours[e]}void 0!==this._pendingActiveFixedPlan&&t-this._pendingActiveFixedPlan.ts>=ri&&(this._pendingActiveFixedPlan=void 0);for(const[e,i]of Object.entries(this._pendingPlanActions))t-i.ts>=ri&&delete this._pendingPlanActions[e]}_getFixedPlans(){const e=this._state("sensor","fixed_plans"),t=e?.attributes||{},i={},r=t.plans;if(r&&"object"==typeof r)for(const[e,t]of Object.entries(r)){const r=Number.parseInt(e,10);if(Number.isNaN(r))continue;const a=t&&"object"==typeof t?t:{};i[r]={charge_hours:this._parseHours((a.charge_hours||[]).join(", ")),discharge_hours:this._parseHours((a.discharge_hours||[]).join(", ")),pv_charge_hours:this._parseHours((a.pv_charge_hours||[]).join(", ")),name:"string"==typeof a.name?a.name:""}}for(const[e,t]of Object.entries(this._pendingFixedPlanHours)){const r=Number.parseInt(e,10);if(Number.isNaN(r))continue;const a=i[r]||{charge_hours:[],discharge_hours:[],pv_charge_hours:[]},s=e=>"charge"===e?"charge_hours":"pv_charge"===e?"pv_charge_hours":"discharge"===e?"discharge_hours":null;for(const[e,i]of Object.entries(t)){const r=Number.parseInt(e,10);if(Number.isNaN(r))continue;const n=s(i.action);let o=!0;for(const e of["charge_hours","discharge_hours","pv_charge_hours"]){const t=e===n;a[e].includes(r)!==t&&(o=!1,a[e]=t?[...a[e],r].sort((e,t)=>e-t):a[e].filter(e=>e!==r))}o&&delete t[r]}0===Object.keys(t).length&&delete this._pendingFixedPlanHours[e],i[r]=a}let a=null==t.active?null:Number.parseInt(t.active,10);a=Number.isNaN(a)?null:a,void 0!==this._pendingActiveFixedPlan&&(this._pendingActiveFixedPlan.value===a?this._pendingActiveFixedPlan=void 0:a=this._pendingActiveFixedPlan.value);for(const[e,t]of Object.entries(this._pendingFixedPlanNames)){const r=Number.parseInt(e,10);if(Number.isNaN(r))continue;const a=i[r]||{charge_hours:[],discharge_hours:[],pv_charge_hours:[],name:""};a.name===t.value?delete this._pendingFixedPlanNames[e]:(a.name=t.value,i[r]=a)}return{plans:i,active:a}}_nextFixedPlanNumber(e){for(let t=1;t<=8;t+=1)if(!e[t])return t;return null}_setFixedPlanHour(e,t,i,r){this._callService("victron_charge_control","set_fixed_plan_hour",{plan:e,hour:t,action:i},r)}_toggleFixedPlanHour(e,t,i,r){const{plans:a}=this._getFixedPlans(),s=a[e]||{charge_hours:[],discharge_hours:[],pv_charge_hours:[]},n=r.includes(t),o=n?"idle":i;if((n?i:s.charge_hours.includes(t)?"charge":s.pv_charge_hours.includes(t)?"pv_charge":s.discharge_hours.includes(t)?"discharge":"idle")===o)return;const l=this._pendingFixedPlanHours[e]||{},c={action:o,ts:Date.now()};l[t]=c,this._pendingFixedPlanHours[e]=l,this._setFixedPlanHour(e,t,o,()=>{this._pendingFixedPlanHours[e]?.[t]===c&&(delete this._pendingFixedPlanHours[e][t],0===Object.keys(this._pendingFixedPlanHours[e]).length&&delete this._pendingFixedPlanHours[e])}),this.requestUpdate()}_activateFixedPlan(e,t){const i={value:t?null:e,ts:Date.now()};this._pendingActiveFixedPlan=i,this._callService("select","select_option",{entity_id:this._eid("select","active_fixed_plan"),option:t?"off":String(e)},()=>{this._pendingActiveFixedPlan===i&&(this._pendingActiveFixedPlan=void 0)}),this.requestUpdate()}_fixedPlanDisplayName(e,t){return t?.name||""||`Fixed Plan ${e}`}_beginFixedPlanRename(e){const{plans:t}=this._getFixedPlans();this._planNameEditing=!0,this._planNameDraft=t[e]?.name||"",this.requestUpdate(),setTimeout(()=>{this.renderRoot?.querySelector(".plan-name-input")?.focus()},0)}_cancelFixedPlanRename(){this._planNameEditing=!1,this._planNameDraft="",this.requestUpdate()}_confirmFixedPlanRename(e){const t=(this._planNameDraft||"").trim().slice(0,10);this._planNameEditing=!1,this._planNameDraft="";const{plans:i}=this._getFixedPlans();if(t!==(i[e]?.name||"")){const i={value:t,ts:Date.now()};this._pendingFixedPlanNames[e]=i,this._callService("victron_charge_control","set_fixed_plan_name",{plan:e,name:t},()=>{this._pendingFixedPlanNames[e]===i&&delete this._pendingFixedPlanNames[e]})}this.requestUpdate()}_removeFixedPlan(e){this._callService("victron_charge_control","remove_fixed_plan",{plan:e}),this._planNameEditing=!1,this._planNameDraft="",this._fixedPlanNumber===e&&(this._fixedPlanNumber=null,this._planPage="auto")}_parseHours(e){return e&&"unknown"!==e&&"unavailable"!==e?e.split(",").map(e=>parseInt(e.trim(),10)).filter(e=>!isNaN(e)&&e>=0&&e<=23):[]}_normalizePlanAction(e){return"charge"===e||"pv_charge"===e||"discharge"===e||"blocked"===e?e:"idle"}_enrichPlanDisplayState(e){const t=this._state("sensor","charge_plan")?.attributes||{},i=e=>Number.isFinite(Date.parse(e.start_time))?String(Date.parse(e.start_time)):`${e.date}:${e.hour}`,r=t.blocked_charging_hours??this._parseHours(this._val("text","blocked_charging_hours")),a=t.blocked_discharging_hours??this._parseHours(this._val("text","blocked_discharging_hours"));return Dt(e).map(e=>{const s=e.hour,n=i(e),o=r.includes(s)||"blocked_charging"===e.action||"blocked"===e.action,l=a.includes(s)||"blocked_discharging"===e.action||"blocked"===e.action;let c=this._normalizePlanAction(e.action);if(null==e.action)for(const[e,r]of[["discharge","discharge_hours"],["charge","charge_hours"],["pv_charge","pv_charge_hours"]])t[r]?.some(e=>i(e)===n)&&(c=e);const d=this._pendingPlanActions[n];return d&&(d.action===c?delete this._pendingPlanActions[n]:c=d.action),{...e,displayAction:c,blockedCharging:o,blockedDischarging:l}})}_hourState(e){const t=this._val("text",e);return null==t||"unavailable"===t||"unknown"===t?null:t}_selectedHours(e){const t=new Set(this._parseHours(e.value));for(const[i,r]of e.queued)r?t.add(i):t.delete(i);return[...t].sort((e,t)=>e-t)}async _toggleHour(e,t){const i=this._hourState(e);if(null===i)return;const r=this._hourEdits[e]??={id:this._eid("text",e),value:i,queued:new Map,earlier:new Set};if(r.queued.set(t,!this._selectedHours(r).includes(t)),this.requestUpdate(),!r.saving){for(r.saving=!0;r.queued.size;){if(r.id!==this._eid("text",e)||null===this._hourState(e)){delete this._hourEdits[e];break}const t=r.value;if(r.value=this._selectedHours(r).join(", "),r.queued.clear(),r.value===t)break;const i=await this._callService("text","set_value",{entity_id:r.id,value:r.value});if(this._hourEdits[e]!==r)return;i?r.earlier.add(t):r.value=t;const a=this._hourState(e);null===a||a===r.value||r.earlier.has(a)||(r.earlier.add(r.value),r.value=a)}r.saving=!1,r.ts=Date.now(),this.requestUpdate()}}_planTimeZone(){return this._state("sensor","charge_plan")?.attributes?.time_zone||this.hass?.config?.time_zone||this._solarForecast.time_zone}_periodLabel(e,t=this._planTimeZone()){return Number.isFinite(e.start)?`${Tt(e.start,t)}–${Tt(e.end,t)}`:`${String(e.hour).padStart(2,"0")}:${String(e.minute||0).padStart(2,"0")}`}_planHourGroups(e){const t=new Map;return e.forEach((e,i)=>{const r=e.start-6e4*(e.minute||0),a=Number.isFinite(r)?r:`${e.date}:${e.hour}`;t.has(a)||t.set(a,{hour:e.hour,start:r,end:r+36e5,index:i,entries:[]}),t.get(a).entries.push(e)}),[...t.values()]}_periodIdentity(e){return e.start_time?`${Date.parse(e.start_time)}:${e.end}`:`${e.date}:${e.hour}`}_editablePeriod(e,t){return null!=e.price&&Number.isFinite(Number(e.price))&&(!Number.isFinite(e.end)||e.end>Date.now())&&(!e.start_time||Number.isFinite(e.start)&&e.end>e.start&&e.start>=t.start&&e.end<=t.end&&Date.parse(e.start_time)===e.start&&Date.parse(e.end_time)===e.end)}_planBarGeometry(e,t,i){const r=e.minute?.25:1,a=(e.minute||0)+(e.end-e.start)/6e4,s=Number.isFinite(a)&&a%60?.25:1;return{x:t+r,w:Math.max(0,i-r-s)}}_setPlanSlotAction(e,t){if(null==e.price||!Number.isFinite(Number(e.price))||Number.isFinite(e.end)&&e.end<=Date.now())return;if(!e.start_time)return this._setPlanHourAction(e.hour,t,e.date);const i=String(Date.parse(e.start_time));if(!(Number.isFinite(e.start)&&e.end>e.start))return;const r={action:t,ts:Date.now()};return this._pendingPlanActions[i]=r,this.requestUpdate(),this._callService("victron_charge_control","set_slot_action",{start_time:e.start_time,action:t},()=>{this._pendingPlanActions[i]===r&&delete this._pendingPlanActions[i]})}_renderSection(e,t,i,r=null){return z`
      <div class="section">
        <div class="section-header">
          <ha-icon .icon=${t}></ha-icon>
          <span>${e}</span>
          ${r?this._renderHelpIcon(e,r):j}
        </div>
        <div class="section-content">${i}</div>
      </div>`}_renderHelpLabel(e,t,i="control-label",r=null,a=""){return z`<button type="button" class="${i} setting-help-label"
      aria-label=${`Help for ${e}`} aria-description=${a||j} title=${a||j} aria-haspopup="dialog"
      @click=${i=>this._openHelp({key:t,label:e,unit:r,source:a},i.currentTarget)}
    >${e}</button>`}_renderHelpIcon(e,t){const i=ei[t]?.[0];return z`<button type="button" class="setting-help-icon"
      aria-label=${`Help for ${e}`} title=${"string"==typeof i?i:`Help for ${e}`} aria-haspopup="dialog"
      @click=${i=>this._openHelp({key:t,label:e},i.currentTarget)}
    ><ha-icon icon="mdi:help-circle-outline"></ha-icon></button>`}_sliderLimits(e){const{min:t=0,max:i=100,step:r=1}=this._state("number",e)?.attributes??{};return{min:t,max:i,step:r}}_powerSource(e){const t=this._state("switch",e),i=t?.attributes??{},r="measured_grid_import_limit"===e?"grid_":"",a=i[`${r}source_entity`],s="string"==typeof a&&/^sensor\.[a-z0-9_]+$/.test(a)?a:"",n=i[`${r}source_configured`]??Boolean(s),o=i[`${r}power_w`];let l=i[`${r}source_available`];if(null==l){const e=this.hass?.states?.[s]?.state;l=void 0===o?"string"==typeof e&&""!==e.trim()&&Number.isFinite(Number(e)):Number.isFinite(o)}return{configured:n,disabled:"on"!==t?.state&&("off"!==t?.state||!n||!0!==l),source:s}}_renderToggle(e,t,i=!1,r="",a=""){const s="on"===this._val("switch",t);return z`
      <div class="control-row toggle-row">
        ${this._renderHelpLabel(e,t,"control-label",null,a)}
        <span class="toggle-tooltip" title=${r||j}
          tabindex=${r?"0":j}
          role=${r?"group":j}
          aria-label=${r?`${e}: ${r}`:j}>
          <ha-switch
            aria-label=${e}
            .checked=${_e(s)}
            .disabled=${i}
            @change=${e=>this._changeSwitch(t,e.currentTarget)}
          ></ha-switch>
        </span>
      </div>`}_renderGridConsumer(){const{configured:e,disabled:t,source:i}=this._powerSource("grid_consumer"),r=e?"Grid Consumer switch is unavailable. Check the power reading.":"Configure a Grid consumer power sensor in the integration options to enable Grid Consumer.";return this._renderToggle("Grid Consumer","grid_consumer",t,t?r:"",i)}_renderBatteryPowerControl(e=!0){const t=this._state("switch","battery_power_control"),i="grid_and_battery"===t?.attributes?.feedback_source,r=this._state("switch","measured_grid_import_limit")?.attributes?.limit_status,a={active:"The grid meter continues to limit charging.",limited:"The grid meter continues to limit charging.",battery_contribution_unknown:"The grid meter continues to limit charging.",import_limit_reached:"Grid charging is paused at the import limit.",grid_meter_unavailable:"Grid charging is paused until the grid meter reports again.",disabled:"The controller uses the normal grid target.",inactive:"The controller uses the normal grid target."}[r],{configured:s,disabled:n,source:o}=this._powerSource("battery_power_control"),l=s?n?"Battery Power Control switch or battery reading is unavailable.":"on"===t.state&&{inactive:"Battery feedback is inactive for the current action; grid-only control is active.",waiting:i?"Waiting for settled grid and battery reports before the next feedback adjustment.":"Waiting for a baseline or settled battery reading before the next feedback adjustment.",active:i?"Measured grid and battery power are controlling the grid target.":"Battery feedback is active; Charge / Discharge Power targets battery watts.",fallback:i?["Grid and battery reports cannot be paired.",a,"Battery feedback resumes when fresh, matching readings arrive."].filter(Boolean).join(" "):"Battery power is invalid, unavailable or stale; grid-only control is active with the existing offsets. Feedback resumes when ready."}[t.attributes.feedback_status]||"":"GX battery power is unavailable. Check the GX connection and battery readings.";return this._renderTogglePair([{label:"Battery Power Control",key:"battery_power_control",disabled:n,tooltip:l,source:o},...e?[{label:"Disable Discharge",key:"disable_discharge",tooltip:["on","off"].includes(this._val("switch","disable_discharge"))?"":"Disable Discharge requires the GX maximum discharge power override."}]:[]])}_renderTogglePair(e){return z`
      <div class="control-row toggle-pair">
        ${e.map(({label:e,key:t,disabled:i=!1,tooltip:r="",source:a})=>{const s=this._val("switch",t),n="on"===s,o=i||"on"!==s&&"off"!==s;return z`
            <div class="toggle-pair-item" title=${r||j}
              tabindex=${o&&r?"0":j}>
              ${this._renderHelpLabel(e,t,"control-label",null,a)}
              <ha-switch
                aria-label=${e}
                .checked=${_e(n)}
                .disabled=${o}
                @change=${e=>this._changeSwitch(t,e.currentTarget)}
              ></ha-switch>
            </div>
          `})}
      </div>`}_renderPlanControls(){const e=this._state("switch","charge_allowed"),t=this._state("switch","discharge_allowed");if(!e||!t)return j;const i="on"===e.state,r="on"===t.state;return z`
      <div class="plan-controls">
        <div class="plan-control-toggle">
          <ha-icon icon="mdi:battery-plus"></ha-icon>
          <span class="plan-control-label">Charge allowed</span>
          <ha-switch aria-label="Charge Allowed"
            .checked=${_e(i)}
            .disabled=${!["on","off"].includes(e.state)}
            @change=${e=>this._changeSwitch("charge_allowed",e.currentTarget)}
          ></ha-switch>
        </div>
        <div class="plan-control-toggle">
          <ha-icon icon="mdi:battery-minus"></ha-icon>
          <span class="plan-control-label">Discharge allowed</span>
          <ha-switch aria-label="Discharge Allowed"
            .checked=${_e(r)}
            .disabled=${!["on","off"].includes(t.state)}
            @change=${e=>this._changeSwitch("discharge_allowed",e.currentTarget)}
          ></ha-switch>
        </div>
      </div>
    `}_renderSlider(e,t,i=""){const r=this._state("number",t);if(!r)return j;const a=Lt(r.state),{min:s,max:n,step:o}=this._sliderLimits(t),l=this._sliderEdit?.key===t?this._sliderEdit:null,c=l?.value??String(a?Number(r.state):s),d=n>s?(Number(c)-s)/(n-s):0;return z`
      <div class="control-row slider-row">
        ${this._renderHelpLabel(e,t,"control-label",i)}
        <div class="slider-wrap">
          <div class="slider-container">
            <input type="range"
              aria-label=${e} aria-description="Hold to drag. Use arrows to preview, Enter to save, Escape to cancel."
              class=${l?.unlocked?"unlocked":""}
              min=${s} max=${n} step=${o}
              .value=${_e(c)}
              .disabled=${!a}
              @input=${e=>this._previewSlider(e.target,t)}
              @keydown=${e=>this._sliderKey(e,t)}
              @blur=${e=>this._finishSlider(e.target)}
              @pointerdown=${e=>this._startSlider(e.target,t,e.pointerId)}
              @pointerup=${e=>this._finishSlider(e.target,!0,e.pointerId)}
              @pointercancel=${e=>this._finishSlider(e.target,!1,e.pointerId)}
              @lostpointercapture=${e=>this._finishSlider(e.target,!1,e.pointerId)}
            />
            ${l?.unlocked?z`<span class="slider-tooltip" style=${`left:calc(${100*d}% + ${16*(.5-d)}px)`}>${c}${i}</span>`:j}
            <div class="slider-hold-progress ${l?l.unlocked?"done":"active":""}"></div>
          </div>
          <span class="slider-value">${a?c+i:"–"}</span>
        </div>
        ${l?.keyboard?z`<small>Enter to save · Escape to cancel</small>`:j}
      </div>`}_sliderCurrent(e){const{min:t,max:i,step:r}=this._sliderLimits(e.key);return!(e.input.disabled||this._eid("number",e.key)!==e.id||this._val("number",e.key)!==e.initial||t!==e.min||i!==e.max||r!==e.step||e.key.endsWith("_price_threshold")&&e.relative!==this._relativeAutoMode())}_startSlider(e,t,i){this._finishSlider();const r=this._val("number",t);if(e.disabled||!Lt(r))return;const a=null==i,s=this._sliderEdit={key:t,id:this._eid("number",t),input:e,pointerId:i,keyboard:a,unlocked:a,initial:r,value:String(Number(r)),...this._sliderLimits(t),relative:this._relativeAutoMode()};a||(s.timer=setTimeout(()=>{this._sliderEdit===s&&(s.unlocked=!0,this.requestUpdate())},1e3)),this.requestUpdate()}_sliderKey(e,t){"Escape"===e.key||"Enter"===e.key?(e.preventDefault(),this._finishSlider(e.target,"Enter"===e.key&&this._sliderEdit?.keyboard)):["ArrowLeft","ArrowRight","ArrowUp","ArrowDown","Home","End","PageUp","PageDown"].includes(e.key)&&(this._sliderEdit||this._startSlider(e.target,t),this._sliderEdit?.keyboard||e.preventDefault())}_previewSlider(e,t){const i=this._sliderEdit;i?.input===e&&i.unlocked&&this._sliderCurrent(i)?(i.value=e.value,this.requestUpdate()):e.value=this._val("number",t)}_finishSlider(e,t=!1,i){const r=this._sliderEdit;if(!r||e&&e!==r.input||null!=i&&i!==r.pointerId)return;clearTimeout(r.timer),this._sliderEdit=null;const a=Number(r.value);r.input.value=this._val("number",r.key),t&&r.unlocked&&this._sliderCurrent(r)&&a!==Number(r.initial)&&Number.isFinite(a)&&a>=r.min&&a<=r.max&&this._setNumber(r.key,a),this.requestUpdate()}_relativeAutoMode(){return"on"===this._val("switch","relative_auto_mode")}_priceThresholdLabel(e){return`${"charge"===e?"Charge":"Discharge"} Price ${this._relativeAutoMode()?"Delta":"Threshold"}`}_priceThresholdContext(){const e=this._state("sensor","charge_plan"),t=["unknown","unavailable"].includes(e?.state)?null:e?.attributes;return{relative:this._relativeAutoMode(),min:Number.isFinite(t?.price_reference_min)?t.price_reference_min:null,max:Number.isFinite(t?.price_reference_max)?t.price_reference_max:null}}_thresholdContextMatches(e,t){const i=this._priceThresholdContext();return e&&e.relative===i.relative&&e.min===i.min&&e.max===i.max&&e.value===this._val("number",`${t}_price_threshold`)}_syncThresholdContext(){const e=this._priceThresholdContext();return this._lastThresholdContext&&e.relative!==this._lastThresholdContext.relative&&(this._pendingThresholds={}),this._thresholdDrag&&!this._thresholdContextMatches(this._thresholdDrag.context,this._thresholdDrag.type)&&this._finishThresholdDrag(!1),this._lastThresholdContext=e,e}_thresholdCutoff(e,t,i){if(!Number.isFinite(t))return null;if(!i.relative)return t;const r="charge"===e?i.max:i.min;return null===r?null:"charge"===e?r-t:r+t}_thresholdChartPrice(e,t,i,r){if(!r||!Number.isFinite(t))return null;const{scaleMin:a,scaleMax:s}=r,n=i?.relative?"charge"===e?i.max:i.min:0,o=e=>2*Number.EPSILON*Math.max(Math.abs(n),Math.abs(t),Math.abs(e)),l=t-a,c=s-t,d=o(a),h=o(s);return l<-d||c<-h?null:l<=d?a:c<=h?s:t}_priceCutoffs(e=this._priceThresholdContext(),t=!1){const i={},r=this._lastThresholdContext&&this._lastThresholdContext.relative!==e.relative?{}:this._pendingThresholds;for(const a of["charge","discharge"]){const s=parseFloat(this._val("number",`${a}_price_threshold`)),n=r[a]?.value,o=void 0!==n&&Math.abs(s-n)<.001;t&&o&&delete r[a],i[`${a}Threshold`]=this._thresholdCutoff(a,o?s:n??s,e)}return i}_svgYToPrice(e,t){const{scaleMin:i,scaleRange:r,padT:a,plotH:s}=t;return i+(a+s-Math.max(a,Math.min(a+s,e)))/s*r}_clientToSvgY(e,t){const i=t.createSVGPoint();i.x=0,i.y=e;return i.matrixTransform(t.getScreenCTM().inverse()).y}_addThresholdDragListeners(){const e={passive:!1,capture:!0};document.addEventListener("pointermove",this._onThresholdPointerMoveBound,e),document.addEventListener("pointerup",this._onThresholdPointerUpBound,e),document.addEventListener("pointercancel",this._onThresholdPointerUpBound,e),window.addEventListener("touchmove",this._onThresholdTouchMoveBound,e)}_removeThresholdDragListeners(){document.removeEventListener("pointermove",this._onThresholdPointerMoveBound,!0),document.removeEventListener("pointerup",this._onThresholdPointerUpBound,!0),document.removeEventListener("pointercancel",this._onThresholdPointerUpBound,!0),window.removeEventListener("touchmove",this._onThresholdTouchMoveBound,!0)}_finishThresholdDrag(e=!0){if(this._removeThresholdDragListeners(),this._thresholdHoldTimer&&(clearTimeout(this._thresholdHoldTimer),this._thresholdHoldTimer=null),!this._thresholdDrag)return;const{type:t,scale:i,unlocked:r,value:a,group:s,pointerId:n,context:o,restore:l}=this._thresholdDrag;if(this._thresholdDrag=null,s.classList.remove("threshold-holding","threshold-unlocked"),this.classList.remove("threshold-drag-active"),void 0!==n&&s.hasPointerCapture)try{s.hasPointerCapture(n)&&s.releasePointerCapture(n)}catch(e){}if(l?.(),e&&r&&null!=a&&this._thresholdContextMatches(o,t)){const e=o.relative||i.direction?a:Math.round(100*a)/100,r=this._pendingThresholds[t]?.value??parseFloat(o.value);if(!(i.direction&&Math.abs(e-r)<1e-10)){const i={value:e};this._pendingThresholds[t]=i,this._setNumber(`${t}_price_threshold`,e,()=>{this._pendingThresholds[t]===i&&(delete this._pendingThresholds[t],this._thresholdDrag?.type===t&&this._finishThresholdDrag(!1))}),this.requestUpdate()}}}_onThresholdPointerDown(e,t,i){e.preventDefault(),e.stopPropagation(),this._thresholdDrag&&this._finishThresholdDrag(!1);const r={...this._syncThresholdContext(),value:this._val("number",`${t}_price_threshold`)};if(r.relative&&null===("charge"===t?r.max:r.min))return;const a=e.currentTarget,s=a.closest("svg"),n=e.pointerId,o=Array.from(a.querySelectorAll("line"),e=>[e,e.getAttribute("y1"),e.getAttribute("y2")]),l=a.querySelector("text"),c=l?.getAttribute("y"),d=3===l?.lastChild?.nodeType?l.lastChild:null,h=d?.nodeValue;if(this._thresholdHoldTimer&&clearTimeout(this._thresholdHoldTimer),this._thresholdDrag={type:t,scale:i,group:a,svgEl:s,pointerId:n,context:r,restore:()=>{o.forEach(([e,t,i])=>{e.setAttribute("y1",t),e.setAttribute("y2",i)}),l&&l.setAttribute("y",c),d&&(d.nodeValue=h)},unlocked:!1,price:null,value:null},a.classList.add("threshold-holding"),this.classList.add("threshold-drag-active"),this._addThresholdDragListeners(),a.setPointerCapture&&void 0!==n)try{a.setPointerCapture(n)}catch(e){}this._thresholdHoldTimer=setTimeout(()=>{this._thresholdDrag&&(this._thresholdDrag.unlocked=!0,a.classList.remove("threshold-holding"),a.classList.add("threshold-unlocked"))},1e3)}_onThresholdPointerMove(e){if(this._syncThresholdContext(),!this._thresholdDrag)return;if(void 0!==this._thresholdDrag.pointerId&&e.pointerId!==this._thresholdDrag.pointerId)return;if(e.preventDefault(),e.stopPropagation(),!this._thresholdDrag.unlocked)return;const{type:t,context:i,scale:r,group:a,svgEl:s}=this._thresholdDrag,n=this._clientToSvgY(e.clientY,s);let o,l=this._svgYToPrice(n,r);if(i.relative||r.direction){const{min:e,max:a,step:s}=this._sliderLimits(`${t}_price_threshold`),n=i.relative?"charge"===t?i.max-l:l-i.min:l,c=Math.round((n-e)/s),d=t=>Math.round(1e10*Math.max(e,Math.min(a,e+t*s)))/1e10;o=d(c);const h=this._thresholdCutoff(t,o,i);if(l=this._thresholdChartPrice(t,h,i,r),null===l){if(o=d(c+(h<r.scaleMin!==(i.relative&&"charge"===t)?1:-1)),l=this._thresholdChartPrice(t,this._thresholdCutoff(t,o,i),i,r),null===l)return}}else l=Math.round(l/r.step)*r.step,l=Math.max(r.scaleMin,Math.min(r.scaleMax,l)),o=l;this._thresholdDrag.price=l,this._thresholdDrag.value=o;const c=r.padT+r.plotH-(l-r.scaleMin)/r.scaleRange*r.plotH;a.querySelectorAll("line").forEach(e=>{e.setAttribute("y1",c),e.setAttribute("y2",c)});const d=a.querySelector("text");d&&(d.setAttribute("y",c+3.5),3===d.lastChild?.nodeType&&(d.lastChild.nodeValue=String(Math.round(10*l)/10)))}_onThresholdTouchMove(e){this._thresholdDrag&&(e.cancelable&&e.preventDefault(),e.stopPropagation())}_onThresholdPointerUp(e){this._thresholdDrag&&(void 0!==this._thresholdDrag.pointerId&&e.pointerId!==this._thresholdDrag.pointerId||(e.preventDefault(),e.stopPropagation(),this._finishThresholdDrag("pointercancel"!==e.type)))}_renderHourChips({key:e,selected:t,activeClass:i="blocked",onClick:r}){const a=e?this._hourState(e):null,s=this._hourEdits[e],n=t??(s?this._selectedHours(s):this._parseHours(a)),o=r??(t=>this._toggleHour(e,t));return z`
      <div class="hour-grid">
        ${ii.map(t=>z`
          <button
            class="hour-chip ${n.includes(t)?i:""}"
            aria-pressed=${n.includes(t)}
            ?disabled=${!!e&&null===a}
            @click=${()=>o(t)}
          >${String(t).padStart(2,"0")}</button>
        `)}
      </div>`}_renderSetpoint({details:e=!1}={}){const t=this._state("sensor","target_setpoint"),i=zt[t?.attributes?.unit_of_measurement??"W"],r=Lt(t?.state)?Number(t.state)*i:null,a=Number.isFinite(r)?r:null,s=e=>e>0?"charge":e<0?"discharge":"idle",n=e=>`${e<0?"−":""}${Math.abs(e).toLocaleString(void 0,{maximumFractionDigits:1})} W`,o=(e=null)=>z`
      <div class="setpoint-result" data-direction=${s(a)}>
        <strong>${null===a?"—":n(a)}${null===e?"":` (${n(e)})`}</strong>
      </div>`;if(!e)return o();const l=t?.attributes?.calculation,c=l&&{battery_feedback_w:0,site_load_w:0,meter_fallback_w:0,...l},d=this._state("switch","battery_power_control")?.attributes?.feedback_source,h=[["setting_w","Setting","Mode power"],["site_load_w","Site load","Estimated net of battery"],["meter_fallback_w","Meter fallback","Adjustment while site load is uncertain"],["battery_feedback_w","Battery feedback","grid_and_battery"===d?"Measured grid − battery":"battery_only"===d?"Applied grid baseline − battery":"Grid source unavailable"],["pv_charge_w","PV charge","Battery share"],["surplus_w","Surplus","15-minute mean"],["grid_consumer_w","Grid consumer","After solar surplus"]],p=null!==a&&c&&[...h.map(([e])=>e),"limits_w"].every(e=>"number"==typeof c[e]&&Number.isFinite(c[e])),u=p&&0!==c.limits_w?h.reduce((e,[t])=>e+c[t],0):null,g=this._state("switch","grid_consumer"),m=h.filter(([e])=>(!["battery_feedback_w","site_load_w","meter_fallback_w"].includes(e)||0!==c?.[e])&&("grid_consumer_w"!==e||"on"===g?.state&&this._powerSource("grid_consumer").configured));return z`
      <div class="setpoint-calculation" role="group" aria-label="Grid setpoint calculation">
        ${o(u)}
        ${p?z`
          <dl class="calculation-terms">
            ${m.map(([e,t,i])=>z`
              <div class="calculation-term" data-direction=${s(c[e])}>
                <dt>${t}</dt>
                <dd>${c[e]>0?"+":""}${n(c[e])}</dd>
                <dd class="calculation-detail">${i}</dd>
              </div>`)}
          </dl>
        `:z`<div class="calculation-unavailable">Calculation unavailable</div>`}
      </div>`}_currentPricesLabel(){const e=this._state("sensor","current_price"),t="Price unavailable";if(!e||"unavailable"===e.state)return t;const i=e.attributes,r=e=>Number.isFinite(e)?`${(100*e).toFixed(2)} ct/kWh`:t;if(i&&("import_price_eur_per_kwh"in i||"export_price_eur_per_kwh"in i)){const e=i.import_price_eur_per_kwh,t=i.export_price_eur_per_kwh;return e===t?r(e):`Buy ${r(e)} · Sell ${r(t)}`}return e.state?.trim()?r(Number(e.state)):t}_renderGxRecovery(e){if(!e||e.migration_pending)return j;if(e.latched)return z`
        <div class="gx-recovery">
          ${this.hass.user?.is_admin&&e.stop_id?z`
            <button class="mode-btn" ?disabled=${!this._canReleaseGxStop(e.stop_id)}
              @click=${()=>this._releaseGxStop(e.stop_id)}>Clear stop to Off</button>
            Choose a mode separately after clearing the stop.
          `:"Ask a Home Assistant administrator to clear the safety stop."}
        </div>`;const t=e.resume_mode;return Nt.includes(t)&&"off"!==t&&"off"===e.mode?z`
      <div class="gx-recovery">
        <button class="mode-btn" ?disabled=${!this._canResumeGxMode(t)}
          @click=${()=>this._resumeGxMode(t)}>Resume previous ${It[t].label}</button>
        ${this.hass.user?.is_admin?"Choosing an active mode ends this one-time offer.":"Ask a Home Assistant administrator to resume."}
        ${"auto"===t?Kt:j}
      </div>`:j}_renderModeSection(e=!1){const t=this._val("select","control_mode"),i=this._gxStatus;return z`
      <!-- Mode & Status -->
      ${this._renderSection("Mode","mdi:cog",z`
        ${this._renderGxRecovery(i)}
        <div class="mode-group">
          ${Nt.map(e=>{const i=It[e];return z`
              <button
                class="mode-btn ${t===e?"active":""}"
                data-mode=${e}
                ?disabled=${!this._canSelectMode(e)}
                aria-pressed=${t===e}
                @click=${()=>this._selectMode(e)}
                title=${i.label}
              >
                <ha-icon .icon=${i.icon}></ha-icon>
                <span class="mode-label">${i.label}</span>
              </button>`})}
        </div>
        ${e?z`<div class="status-row">
          <div class="status-item">
            <ha-icon icon="mdi:currency-eur"></ha-icon>
            <span>${this._currentPricesLabel()}</span>
          </div>
        </div>
        `:j}
      `,"control_mode")}`}_renderGxConnection(){const e=this._gxStatus?.connected,[t,i]=!0===e?["GX online","mdi:lan-connect"]:!1===e?["GX offline","mdi:lan-disconnect"]:["GX status unavailable","mdi:lan-pending"];return z`<ha-icon class="gx-connection" data-connected=${e??j}
      .icon=${i} role="img" aria-label=${t} title=${t}></ha-icon>`}_gxMessages(){const e=this._gxStatus,t=[],i=[];if(!e)return i.push(["Control unavailable","GX status unavailable"]),{errors:t,warnings:i};const r=e.cleanup?.filter(e=>Object.hasOwn(be,e)).map(e=>be[e])||[],a=e.latched?Se(e.reason):null,s=e.blocker?Se(e.blocker):e.conflicts?.length?Se(e.conflicts.join(", ")):jt(e)?ke(e.required_unavailable):null,n=!e.connected||!!s||e.latched||e.conflict||e.migration_pending||e.cleanup?.length>0,o=e.migration_pending?"Complete GX setup in Repairs":e.conflict?"Review GX control conflict in Repairs":Nt.includes(e.resume_mode)&&"off"!==e.resume_mode?"Review previous mode in Repairs":null;if(a&&t.push(["Safety stop",a]),e.migration_pending?i.push(["GX setup required","Complete setup before selecting an active mode."]):s&&s!==a?t.push(["Current blocker",s]):e.connected||a?e.conflict&&!a?t.push(["Current blocker","GX control conflict"]):n||Nt.includes(e.mode)||i.push(["Control unavailable","The current mode is unknown."]):t.push(["Current blocker","GX disconnected"]),e.cleanup?.length&&i.push(["Pending cleanup",r.join(", ")||"Details unavailable"]),e.warnings)for(const[t,r]of Object.entries(be))e.warnings[t]&&i.push([r,Se(e.warnings[t])]);return!o||e.migration_pending||e.conflict||i.push(["Previous mode available",It[e.resume_mode].label]),{errors:t,warnings:i,repair:o,blocked:n,off:!n&&"off"===e.mode}}_renderGxTargets(e){return z`
      <div class="gx-targets">
        <table aria-label="GX targets and latest commands">
          <thead>
            <tr><th>Command</th><th>Requested</th><th>Effective</th><th>Observed</th></tr>
          </thead>
          <tbody>
            ${Object.entries(be).map(([t,i])=>{const r=e.commands?.[t],a=we.includes(r?.state)?r.state:"—",s=e.observed?.[t],n=Gt(e.ages?.[t]);return z`
                <tr>
                  <th scope="row">${i}<span>${a}</span></th>
                  <td>${Vt(t,r?.requested)}</td>
                  <td>${Vt(t,r?.value)}</td>
                  <td>
                    ${Number.isFinite(s)?Vt(t,s):ye(e.capabilities?.[t])}
                    ${n?z`<span>· ${n}</span>`:j}
                  </td>
                </tr>`})}
          </tbody>
        </table>
      </div>
      <small>Confirmed means the GX reported a matching value. Actual power can differ.</small>`}_renderGxEvidence(){const e=this._gxStatus;if(!e)return j;const t=e.latched&&e.last_watchdog?.command,i=Gt((Date.now()-Date.parse(e.last_communication))/1e3),r=["soc","grid_power","battery_power"],a=Object.keys(xe).filter(t=>!r.includes(t)&&e.capabilities?.[t]&&!["valid","inactive"].includes(e.capabilities[t])),s=t=>{const i=e.measured?.[t],r=Gt(e.ages?.[t]);return z`<div>
        <dt>${xe[t]}</dt>
        <dd>${Number.isFinite(i)?`${i}${"soc"===t?"%":" W"}`:ye(e.capabilities?.[t])}${r?` · ${r}`:""}</dd>
      </div>`};return z`
      <details class="fold" data-fold="gx" ?open=${this._folds.gx}>
        <summary><ha-icon icon="mdi:access-point"></ha-icon>GX status</summary>
        ${"ram"===t?.role&&we.includes(t.state)?z`
          <div>At stop · RAM ${t.state} · Requested ${Vt("ram",t.requested)}
            · Effective ${Vt("ram",t.value)} · Observed ${Vt("ram",t.observation?.value)}</div>
        `:j}
        ${this._renderGxTargets(e)}
        <dl class="gx-readings">
          <div><dt>Last communication</dt><dd>${i?`${i} ago`:"unavailable"}</dd></div>
          ${r.map(s)}
        </dl>
        ${a.length?z`
          <details>
            <summary>Unavailable capabilities (${a.length})</summary>
            <dl class="gx-readings">${a.map(s)}</dl>
          </details>`:j}
      </details>
    `}_renderOverviewView(){return z`
      ${this._renderModeSection(!0)}
      <div class="section">
        <div class="section-header setpoint-header">
          <ha-icon icon="mdi:transmission-tower"></ha-icon>
          ${this._renderHelpLabel("Grid Setpoint","target_setpoint","section-title")}
          ${this._renderSetpoint()}
        </div>
      </div>
      ${this._renderSection("Settings","mdi:cog",z`
        ${this._renderTogglePair([{label:"Charge Allowed",key:"charge_allowed"},{label:"Discharge Allowed",key:"discharge_allowed"}])}
        <div class="overview-toggle-row">
          ${this._renderBatteryPowerControl(!1)}
          <div>${this._renderGridConsumer()}</div>
        </div>
      `)}
      ${this._renderGxEvidence()}`}_renderControlsView(){const e=this._powerSource("measured_grid_import_limit"),t="on"===this._val("switch","grid_feed_in_control"),i=this._relativeAutoMode(),r=!["on","off"].includes(this._val("switch","relative_auto_mode"));return z`
      ${this._renderModeSection()}

      <!-- Charge / Discharge -->
      ${this._renderSection("Charge / Discharge","mdi:battery-charging",z`
        ${this._renderTogglePair([{label:"Charge Allowed",key:"charge_allowed"},{label:"Discharge Allowed",key:"discharge_allowed"}])}
        ${this._renderBatteryPowerControl()}
        ${this._renderGridConsumer()}
        ${this._renderSlider("Charge Power","charge_power"," W")}
        ${this._renderSlider("Discharge Power","discharge_power"," W")}
        ${this._renderSlider("PV Charging Battery Share","pv_charging_battery_share"," %")}
      `)}

      <!-- Battery Limits -->
      ${this._renderSection("Battery Limits","mdi:battery-medium",z`
        ${this._renderSlider("Min SOC","min_soc","%")}
        ${this._renderSlider("Max SOC","max_soc","%")}
        ${this._renderSlider("SOC Hysteresis","soc_hysteresis","%")}
      `)}

      <!-- Grid Settings -->
      ${this._renderSection("Grid Settings","mdi:transmission-tower",z`
        ${this._renderSlider("Idle Setpoint","idle_setpoint"," W")}
        ${this._renderSlider("Min Grid Setpoint","min_grid_setpoint"," W")}
        ${this._renderSlider("Max Grid Setpoint","max_grid_setpoint"," W")}
        ${this._renderToggle("Measured Grid Import Limit","measured_grid_import_limit",e.disabled,e.disabled?"Switch unavailable. Check the grid power source in the integration settings.":"",e.source)}
      `)}

      <!-- Keep automatic scheduling settings available in every control mode. -->
      ${this._renderSection("Auto Mode","mdi:auto-fix",z`
        <div class="auto-mode-toggles">
          <div class="control-row toggle-row relative-mode-toggle">
            ${this._renderHelpLabel("Absolute","absolute_auto_mode")}
            <span class="toggle-tooltip"
              title=${r?"Relative Auto Mode switch is unavailable; absolute price settings are shown.":j}
              tabindex=${r?"0":j}
              role=${r?"group":j}
              aria-label=${r?"Relative Auto Mode switch is unavailable; absolute price settings are shown.":j}>
              <ha-switch aria-label="Relative Auto Mode"
                .checked=${_e(i)}
                .disabled=${r}
                @change=${e=>this._changeSwitch("relative_auto_mode",e.currentTarget)}
              ></ha-switch>
            </span>
            ${this._renderHelpLabel("Relative","relative_auto_mode")}
          </div>
        </div>
        ${this._renderSlider("Charge Duration","cheapest_hours_auto_charge"," h")}
        ${this._renderSlider("Discharge Duration","expensive_hours_auto_discharge"," h")}
        ${this._renderSlider(this._priceThresholdLabel("charge"),"charge_price_threshold"," ct/kWh")}
        ${this._renderSlider(this._priceThresholdLabel("discharge"),"discharge_price_threshold"," ct/kWh")}
      `)}

      ${this._renderSection("Price formulas","mdi:currency-eur",z`
        ${this._renderPriceFormulaField("buy_price","Import price formula")}
        ${this._renderPriceFormulaField("sell_price","Export price formula")}
      `,"price_formulas")}

      <!-- Grid Feed-in -->
      ${this._renderSection("Grid Feed-in","mdi:solar-power",z`
        ${this._renderTogglePair([{label:"Feed-in Control",key:"grid_feed_in_control"},{label:"Control DC Coupled Feed In",key:"control_dc_coupled_feed_in"}])}
        ${t?z`
          ${this._renderSlider("Price Threshold","grid_feed_in_price_threshold"," ct/kWh")}
          ${this._renderSlider("Default Max Feed-in","default_max_grid_feed_in"," W")}
          ${this._renderSlider("Reduced Max Feed-in","reduced_max_grid_feed_in"," W")}
        `:j}
      `)}

      <!-- Blocked Hours -->
      ${this._renderSection("Blocked Hours","mdi:clock-alert",z`
        <div class="blocked-group">
          ${this._renderHelpLabel("Charging","blocked_charging_hours","blocked-label")}
          ${this._renderHourChips({key:"blocked_charging_hours"})}
        </div>
        <div class="blocked-group">
          ${this._renderHelpLabel("Discharging","blocked_discharging_hours","blocked-label")}
          ${this._renderHourChips({key:"blocked_discharging_hours"})}
        </div>
      `)}

      <!-- Replan Hours -->
      ${this._renderSection("Replan Hours","mdi:calendar-refresh",z`
        <div class="blocked-group">
          ${this._renderHelpLabel("Recalculation Hours","replan_hours","blocked-label")}
          ${this._renderHourChips({key:"replan_hours",activeClass:"replan"})}
        </div>
      `)}

      <!-- Action buttons -->
      <div class="actions">
        <button class="action-btn primary"
          @click=${()=>this._pressButton("recalculate_schedule")}>
          <ha-icon icon="mdi:refresh"></ha-icon>
          Recalculate
        </button>
        <button class="action-btn"
          @click=${()=>this._callService("victron_charge_control","clear_schedule",{})}>
          <ha-icon icon="mdi:delete-outline"></ha-icon>
          Clear Schedule
        </button>
        ${this._renderHelpIcon("Schedule actions","schedule_actions")}
      </div>`}_renderPriceChart(e,{chargeThreshold:t=null,dischargeThreshold:i=null,thresholdContext:r,scale:a=null,chartId:s="today",direction:n,priceKey:o="price"}={}){const l=(e=Dt(e)).map(e=>e[o]).filter(Number.isFinite);if(!n&&!l.length)return null;this._chartPeriods[s]=e;const c=this._planHourGroups(e),d=e=>this._hourPriceDetails(e,void 0!==n),h=n?`-${s}`:"";a??=this._priceChartScale(l);const{scaleMin:p=-1,scaleMax:u=1}=a??{},g=u-p||1,m=Date.now(),v=600,f=n?210:280,_=50,b=40,x=38,y=510,w=f-x-30,$=e.length,k=e[0].start,S=e.at(-1).end,C=Number.isFinite(k)&&S>k,P=t=>_+(C?(e[t].start-k)/(S-k):t/$)*y,A=t=>C?(e[t].end-e[t].start)/(S-k)*y:y/$,M=e=>x+w-(e-p)/g*w,T=a&&p<=0&&u>=0,D=this._thresholdChartPrice("charge",t,r,a),E=this._thresholdChartPrice("discharge",i,r,a),R=n?4:5,F=Array.from({length:a?R+1:0},(e,t)=>{const i=p+g*t/R;return{val:Math.round(10*i)/10,y:M(p+g*t/R)}});return L`
      <svg class="plan-chart" viewBox="0 0 ${v} ${f}" preserveAspectRatio="xMidYMid meet">
        ${this._renderPlanPatterns(h)}

        <!-- Grid lines -->
        ${F.map(e=>L`
          <line x1="${_}" y1="${e.y}" x2="${560}" y2="${e.y}"
            stroke="var(--vcc-border, #e0e0e0)" stroke-width="0.5"
            stroke-dasharray="${0===e.val?"none":"4,3"}" />
        `)}

        <!-- Zero line (bold) -->
        ${T?L`
          <line x1="${_}" y1="${M(0)}" x2="${560}" y2="${M(0)}"
            stroke="var(--vcc-text2, #757575)" stroke-width="1" />
        `:j}

        <!-- Bars -->
        ${e.map((e,t)=>{const i=e[o];if(!Number.isFinite(i))return j;const r=P(t),a=A(t),{x:s,w:l}=this._planBarGeometry(e,r,a),c=M(i),d=T?M(0):x+w,p=Math.abs(c-d)||(n?2:1),u=n&&0===i?d-p:Math.min(c,d),g=Number.isFinite(e.end)&&e.end<=m,v=e.start<=m&&m<e.end;return L`
            <g pointer-events="none">
              ${this._renderPlanBar(e,{x:s,w:l,colX:r,colW:a,padT:x,plotH:w,barY:u,barH:p,isPast:g,isCurrent:v,price:i,direction:n,patternSuffix:h})}
            </g>
          `})}

        ${c.map(e=>this._renderHourTarget(e,s,{x:C?_+(e.start-k)/(S-k)*y:P(e.index),width:C?36e5/(S-k)*y:A(e.index),top:x,height:w},d(e),!n))}

        <!-- Y-axis labels -->
        ${F.map(e=>L`
          <text x="${44}" y="${e.y+3.5}" text-anchor="end"
            class="plan-axis-label">${e.val}</text>
        `)}

        <!-- Charge threshold line (interactive) -->
        ${"discharge"!==n&&null!==D?(()=>{const e=this._state("number","charge_price_threshold")?.attributes?.step??.01,t={scaleMin:p,scaleMax:u,scaleRange:g,padT:x,plotH:w,padL:_,padR:b,chartW:v,step:e,direction:n};return L`
          <g class="threshold-line-group" data-type="charge"
            @pointerdown=${e=>this._onThresholdPointerDown(e,"charge",t)}>
            <line x1="${_}" y1="${M(D)}" x2="${560}" y2="${M(D)}"
              stroke="transparent" stroke-width="22" class="threshold-hit-area" />
            <line x1="${_}" y1="${M(D)}" x2="${560}" y2="${M(D)}"
              stroke="var(--vcc-success, #4caf50)" stroke-width="1.5" stroke-dasharray="6,4" class="threshold-visible-line" />
            <text x="${564}" y="${M(D)+3.5}" text-anchor="start"
              class="plan-threshold-label" fill="var(--vcc-success, #4caf50)">${Math.round(10*D)/10}</text>
          </g>`})():j}

        <!-- Discharge threshold line (interactive) -->
        ${"charge"!==n&&null!==E?(()=>{const e=this._state("number","discharge_price_threshold")?.attributes?.step??.01,t={scaleMin:p,scaleMax:u,scaleRange:g,padT:x,plotH:w,padL:_,padR:b,chartW:v,step:e,direction:n};return L`
          <g class="threshold-line-group" data-type="discharge"
            @pointerdown=${e=>this._onThresholdPointerDown(e,"discharge",t)}>
            <line x1="${_}" y1="${M(E)}" x2="${560}" y2="${M(E)}"
              stroke="transparent" stroke-width="22" class="threshold-hit-area" />
            <line x1="${_}" y1="${M(E)}" x2="${560}" y2="${M(E)}"
              stroke="#ff6600" stroke-width="1.5" stroke-dasharray="6,4" class="threshold-visible-line" />
            <text x="${564}" y="${M(E)+3.5}" text-anchor="start"
              class="plan-threshold-label" fill="var(--vcc-warning, #ff6600)">${Math.round(10*E)/10}</text>
          </g>`})():j}

        <!-- Y-axis unit -->
        <text x="${62}" y="${24}" text-anchor="end"
          class="plan-axis-unit">ct/kWh</text>

        <!-- X-axis labels (every 2 hours) -->
        ${c.map(e=>{const t=e.start<=m&&m<e.end;if(!t&&e.hour%2!=0)return j;const i=C?_+((e.start+e.end)/2-k)/(S-k)*y:P(e.index)+A(e.index)/2;return L`
            <text x="${i}" y="${f-6}" text-anchor="middle"
              class="plan-axis-label ${t?"plan-current-hour":""}"
            >${String(e.hour).padStart(2,"0")}</text>
          `})}

        ${this._renderHourTooltip(s,c,d,n)}
      </svg>
    `}_renderPlanLegendButton(){return z`
      <button type="button" class="action-btn plan-legend-btn" aria-haspopup="dialog"
        @click=${()=>this.renderRoot.querySelector(".plan-legend-dialog").showModal()}>
        <ha-icon icon="mdi:format-list-bulleted" aria-hidden="true"></ha-icon>
        Legend
      </button>`}_renderPlanLegendDialog(e){return z`
      <dialog class="plan-legend-dialog" aria-labelledby="plan-legend-title"
        @click=${e=>{e.target===e.currentTarget&&e.currentTarget.close()}}>
        <div class="vcc-help-dialog">
          <div class="vcc-help-header">
            <span class="vcc-help-title" id="plan-legend-title">Legend</span>
            <button type="button" class="vcc-help-close" aria-label="Close legend" autofocus
              @click=${e=>e.currentTarget.closest("dialog").close()}>
              <ha-icon icon="mdi:close"></ha-icon>
            </button>
          </div>
          <div class="vcc-help-body">
            ${this._renderPlanActionLegend()}
            ${e}
          </div>
        </div>
      </dialog>`}_renderPlanActionLegend(){return z`
      <div class="plan-legend-item">
        <span class="plan-legend-dot" style="background: var(--vcc-success)"></span>
        <span>Charge</span>
      </div>
      <div class="plan-legend-item">
        <span class="plan-legend-dot" style="background: var(--vcc-warning)"></span>
        <span>Discharge</span>
      </div>
      <div class="plan-legend-item">
        <span class="plan-legend-dot" style="background: var(--vcc-disabled)"></span>
        <span>Idle</span>
      </div>
      <div class="plan-legend-item">
        <span class="plan-legend-dot" style="background: var(--vcc-pv-charge); opacity: 0.5"></span>
        <span>PV Charge</span>
      </div>
      <div class="plan-legend-item">
        <span class="plan-legend-dot plan-legend-dot-hatched" style="--legend-base: var(--vcc-success); --legend-hatch: var(--vcc-blocked-discharging)"></span>
        <span>Charge + Blocked Discharge</span>
      </div>
      <div class="plan-legend-item">
        <span class="plan-legend-dot plan-legend-dot-hatched" style="--legend-base: var(--vcc-warning); --legend-hatch: var(--vcc-blocked-charging)"></span>
        <span>Discharge + Blocked Charge</span>
      </div>
      <div class="plan-legend-item">
        <span class="plan-legend-dot plan-legend-dot-hatched" style="--legend-base: var(--vcc-blocked-both); --legend-hatch: var(--vcc-bg)"></span>
        <span>Blocked Both</span>
      </div>
      <div class="plan-legend-item">
        <span class="plan-legend-dot plan-legend-dot-current"></span>
        <span>Current</span>
      </div>
    `}_renderPlanPatterns(e=""){return L`
      <defs>
        <pattern id="plan-hatch-blocked-charging${e}" patternUnits="userSpaceOnUse" width="10" height="10">
          <path d="M-2,12 L12,-2"
            stroke="var(--vcc-blocked-charging, #2e7d32)" stroke-width="1.8" opacity="0.95" />
        </pattern>
        <pattern id="plan-hatch-blocked-discharging${e}" patternUnits="userSpaceOnUse" width="10" height="10">
          <path d="M-2,12 L12,-2"
            stroke="var(--vcc-blocked-discharging, #ef6c00)" stroke-width="1.8" opacity="0.95" />
        </pattern>
        <pattern id="plan-hatch-blocked-both${e}" patternUnits="userSpaceOnUse" width="10" height="10">
          <path d="M-2,12 L12,-2"
            stroke="var(--vcc-bg, #fff)" stroke-width="1.8" opacity="0.95" />
        </pattern>
      </defs>`}_renderPlanBar(e,{x:t,w:i,colX:r,colW:a,padT:s,plotH:n,barY:o,barH:l,isPast:c,isCurrent:d,price:h=e.price,direction:p,patternSuffix:u=""}){const g=e=>{switch(e){case"charge":return"var(--vcc-success, #4caf50)";case"pv_charge":return"var(--vcc-pv-charge, #ffb74d)";case"discharge":return"#ff6600";case"blocked":return"var(--vcc-blocked-both, #f44336)";default:return"var(--vcc-disabled, #bdbdbd)"}},m=e.displayAction||e.action,v=!p||m===p||"blocked"===m||"charge"===p&&"pv_charge"===m?m:"idle",f=c?null:(e=>e.blockedCharging&&e.blockedDischarging?`url(#plan-hatch-blocked-both${u})`:e.blockedCharging?`url(#plan-hatch-blocked-charging${u})`:e.blockedDischarging?`url(#plan-hatch-blocked-discharging${u})`:null)(e),_=!c&&"pv_charge"===v,b=g(c||_?"idle":v);return L`
      ${_?L`
        <!-- PV Charge background column (light orange) -->
        <rect class="plan-pv-column"
          x="${r}" y="${s}" width="${a}" height="${n}"
          fill="var(--vcc-pv-charge, #ffb74d)" opacity="0.10" rx="1.5"
          pointer-events="none" />
      `:j}
      ${null!=h?L`<rect class="plan-price-bar"
        x="${t}" y="${o}" width="${i}" height="${l}"
        fill="${b}"
        opacity="${c?.35:d?1:.7}"
        rx="1.5"
      />`:j}
      ${null!=h&&f?L`
        <rect
          x="${t}" y="${o}" width="${i}" height="${l}"
          fill="${f}"
          opacity="${d?1:.9}"
          rx="1.5"
        />
      `:j}
      ${d?L`
        <rect x="${t-1}" y="${s}" width="${i+2}" height="${n}"
          fill="none" stroke="var(--vcc-accent, #03a9f4)"
          stroke-width="1.5" stroke-dasharray="4,3" rx="2" />
      `:j}
    `}_directionalPriceDetails(e){const t=e=>Number.isFinite(e)?`${e.toFixed(2)} ct/kWh`:"unavailable";return`Import ${t(e.import_price)} · Export ${t(e.export_price)}`}_hourPriceDetails(e,t=!1){const i=e=>null==e?"unavailable":`${Number(e).toFixed(2)} ct/kWh`;return e.entries.map(e=>{if(t){const t=e.displayAction||e.action,i=Ut[t]?.label||("blocked"===t?"Blocked":"Idle");return`${this._periodLabel(e)} · ${this._directionalPriceDetails(e)} · ${i}`}const r="export_price"in e?`Buy ${i(e.import_price)} · Sell ${i(e.export_price)}`:`Price: ${i(e.price)}`;return`${this._periodLabel(e)} · ${r}`})}_renderHourTooltip(e,t,i=e=>this._hourPriceDetails(e),r){if(this._pickerBar||this._tooltipBar?.chartId!==e)return j;const a=t.find(e=>e.index===this._tooltipBar.index);if(!a)return j;if(r){const e=e=>Number.isFinite(e)?e.toFixed(2):"—";return L`<foreignObject class="plan-hour-tooltip" x=${a.hour<12?306:54} y="40" width="250" height="136" pointer-events="none" aria-hidden="true">
        ${z`<div class="plan-hour-details plan-price-details">
          <strong>${this._periodLabel(a)} · ct/kWh</strong>
          <table>
            <thead><tr><th>From</th><th>Import</th><th>Export</th><th>Plan</th></tr></thead>
            <tbody>${a.entries.map(t=>{const i=t.displayAction||t.action,r=`${String(t.hour).padStart(2,"0")}:${String(t.minute||0).padStart(2,"0")}`;return z`<tr><td>${r}</td><td>${e(t.import_price)}</td><td>${e(t.export_price)}</td><td>${Ut[i]?.label||("blocked"===i?"Blocked":"Idle")}</td></tr>`})}</tbody>
          </table>
        </div>`}
      </foreignObject>`}return L`<foreignObject class="plan-hour-tooltip" x="56" y="40" width="488" height="210" pointer-events="none" aria-hidden="true">
      ${z`<div class="plan-hour-details">
        <strong>${this._periodLabel(a)}</strong>
        ${i(a).map(e=>z`<div>${e}</div>`)}
      </div>`}
    </foreignObject>`}_renderHourTarget(e,t,{x:i,width:r,top:a,height:s},n=this._hourPriceDetails(e),o=!0){const l=()=>{this._pickerBar||(clearTimeout(this._tooltipHideTimer),this._tooltipHideTimer=null,this._tooltipBar={chartId:t,index:e.index},this.requestUpdate())},c=()=>{this._tooltipBar?.chartId===t&&this._tooltipBar.index===e.index&&(this._tooltipBar=null,this.requestUpdate())},d=n.join(" · "),h=e.entries.some(t=>this._editablePeriod(t,e));return L`<g class="plan-bar-group" tabindex="0" role=${h?"button":"img"}
      data-past=${e.end<=Date.now()?"true":"false"} data-readonly=${String(!h)}
      aria-label=${`${this._periodLabel(e)} · ${h?"Click for information; hold, right-click or press Enter or Space to choose intervals and action":"No editable price intervals"} · ${d}`}
      @mouseenter=${l} @focus=${l} @mouseleave=${c} @blur=${c}
      @keydown=${i=>this._onBarKeyDown(i,t,e.index)}
      @click=${i=>this._onBarClick(i,t,e.index)}
      @contextmenu=${i=>this._onBarContextMenu(i,t,e.index)}
      @pointerdown=${i=>this._onBarPointerDown(i,t,e.index)}
      @pointermove=${e=>this._onBarPointerMove(e)} @pointerup=${e=>this._onBarPointerUp(e)}
      @pointercancel=${e=>this._onBarPointerUp(e)} @pointerleave=${e=>this._onBarPointerUp(e)}>
      <rect class="plan-bar-hit" x=${i} y=${a} width=${r} height=${s} fill="transparent" pointer-events="all" />
      ${o?L`<title>${this._periodLabel(e)} · ${d}${h?" · Click for information; hold or right-click to choose intervals and action":""}</title>`:j}
    </g>`}_pickerRows(e){return(e.entries.some(e=>e.end-e.start===9e5)&&e.entries.every(t=>!Number.isFinite(t.start)||(t.start-e.start)%9e5==0)?[0,1,2,3].map(t=>{const i=e.start+9e5*t;return e.entries.find(e=>e.start===i)||{start:i,end:i+9e5,price:null}}).filter((e,t,i)=>!i.slice(0,t).some(t=>t.end>e.start)):e.entries).map(t=>t.start<e.start||t.end>e.end?{start:Math.max(t.start,e.start),end:Math.min(t.end,e.end),price:null,unavailableReason:"Source interval spans another hour"}:t)}_currentPickerPeriod(e){const t=this._pickerBar;if(!t)return null;const i=this._chartPeriods[t.chartId]?.find(t=>this._periodIdentity(t)===this._periodIdentity(e));if(!i||!this._editablePeriod(i,t.group))return null;const r=this._state("sensor","charge_plan"),a=r?.attributes?.plan;if(!r?.state||["unknown","unavailable"].includes(r.state)||!Array.isArray(a))return null;const s=Dt(a).find(t=>this._periodIdentity(t)===this._periodIdentity(e));return s&&this._editablePeriod(s,t.group)?i:null}_togglePickerPeriod(e){if(this._pickerApplying||!this._currentPickerPeriod(e))return;const t=this._periodIdentity(e),i=this._pickerBar.selected;i.has(t)?i.delete(t):i.add(t),this.requestUpdate()}async _applyPickerAction(e){const t=this._pickerBar;if(!t||this._pickerApplying||!["charge","pv_charge","discharge","idle"].includes(e))return;const i=t.rows.filter(e=>t.selected.has(this._periodIdentity(e)));if(!i.length)return;const r=i.map(e=>this._currentPickerPeriod(e)).filter(Boolean);this._pickerApplying=!0,t.result="",this.requestUpdate();const a=await Promise.all(r.map(t=>this._setPlanSlotAction(t,e)));if(this._pickerApplying=!1,this._pickerBar!==t)return void this.requestUpdate();const s=a.filter(Boolean).length;s!==i.length?(t.selected.clear(),t.result=`${s} of ${i.length} intervals updated. ${i.length-r.length} unavailable; ${a.filter(e=>!e).length} failed. Select available intervals to try again.`,this.requestUpdate()):this._closePicker()}_renderPlanPicker(){const e=this._pickerBar;if(!e)return j;const t=/^(today|tomorrow)-(charge|discharge)$/.test(e.chartId),i=e.rows.filter(t=>e.selected.has(this._periodIdentity(t))&&this._currentPickerPeriod(t)).length;return z`<div class="vcc-help-overlay" role="presentation"
      @click=${e=>{e.target===e.currentTarget&&this._closePicker()}}>
      <div class="vcc-help-dialog plan-picker" role="dialog" aria-modal="true" aria-labelledby="plan-picker-title">
        <div class="vcc-help-header">
          <span class="vcc-help-title" id="plan-picker-title">${this._periodLabel(e.group)}</span>
          <button type="button" class="vcc-help-close" aria-label="Close hour picker" @click=${()=>this._closePicker()}>✕</button>
        </div>
        <div class="plan-picker-periods" aria-label="Intervals to change">
          ${e.rows.map(i=>{const r=this._currentPickerPeriod(i),a=!!r,s=i.end-i.start===9e5?Tt(i.start,this._planTimeZone()):this._periodLabel(i),n=i.unavailableReason||(i.end<=Date.now()?"Past":null==i.price?"Price unavailable":"Interval changed or unavailable"),o=a&&(t?this._directionalPriceDetails(r):`${Number(r.price).toFixed(2)} ct/kWh`),l=a?`${o} · ${Ut[r.displayAction||r.action]?.label||"Idle"}`:n;return z`<button type="button" class="plan-picker-period" aria-pressed=${String(a&&e.selected.has(this._periodIdentity(i)))}
              ?disabled=${!a||this._pickerApplying} @click=${()=>this._togglePickerPeriod(i)}>
              <strong>${s}</strong><span>${l}</span>
            </button>`})}
        </div>
        <div class="plan-picker-actions" aria-label="Apply action to selected intervals">
          ${["charge","pv_charge","discharge","idle"].map(e=>z`<button type="button" class="plan-picker-btn"
            data-action=${e} ?disabled=${!i||this._pickerApplying} @click=${()=>this._applyPickerAction(e)}>${Ut[e].label}</button>`)}
        </div>
        ${this._pickerApplying||e.result?z`<div role="status" aria-live="polite">${this._pickerApplying?"Applying selected intervals…":e.result}</div>`:j}
        ${this._lastServiceError?z`<div class="warning">Service call failed: ${this._lastServiceError.message}</div>`:j}
      </div>
    </div>`}_onPickerKeyDown(e){if(!this._pickerBar)return;if("Escape"!==e.key&&"Esc"!==e.key||(e.preventDefault(),this._closePicker()),"Tab"!==e.key)return;const t=[...this.renderRoot?.querySelectorAll(".plan-picker button:not([disabled])")||[]];if(!t.length)return;const i=t.indexOf(this.renderRoot.activeElement);e.preventDefault(),t[(i+(e.shiftKey?-1:1)+t.length)%t.length].focus()}_onBarKeyDown(e,t,i){if("Escape"===e.key)return e.preventDefault(),void this._closePicker();(["Enter"," ","ContextMenu"].includes(e.key)||e.shiftKey&&"F10"===e.key)&&(e.preventDefault(),"true"!==e.currentTarget.dataset.past&&"true"!==e.currentTarget.dataset.readonly&&this._openPicker(t,i,e.currentTarget))}_onBarClick(e,t,i){return this._barLongPressFired?(this._barLongPressFired=!1,e.preventDefault(),void e.stopPropagation()):"history"===t&&this._tooltipBar?.chartId===t&&this._tooltipBar?.index===i?(this._tooltipBar=null,this._tooltipHideTimer&&(clearTimeout(this._tooltipHideTimer),this._tooltipHideTimer=null),void this.requestUpdate()):(this._tooltipBar={chartId:t,index:i},this._pickerBar&&this._closePicker(),this._tooltipHideTimer&&clearTimeout(this._tooltipHideTimer),this._tooltipHideTimer=setTimeout(()=>{this._tooltipBar=null,this._tooltipHideTimer=null,this.requestUpdate()},1e4),void this.requestUpdate())}_onBarContextMenu(e,t,i){e.preventDefault(),e.stopPropagation();const r=e.currentTarget;"true"!==r?.dataset?.past&&"true"!==r?.dataset?.readonly&&this._openPicker(t,i,r)}_onBarPointerDown(e,t,i){if(void 0!==e.button&&0!==e.button)return;const r=e.currentTarget;"true"!==r?.dataset?.past&&"true"!==r?.dataset?.readonly&&(this._barLongPressFired=!1,this._barHoldTimer&&clearTimeout(this._barHoldTimer),this._barHoldStart={x:e.clientX,y:e.clientY},this._barHoldTimer=setTimeout(()=>{this._barHoldTimer=null,this._barLongPressFired=!0,this._openPicker(t,i,r)},500))}_onBarPointerUp(e){this._barHoldTimer&&(clearTimeout(this._barHoldTimer),this._barHoldTimer=null),this._barHoldStart=null}_onBarPointerMove(e){if(!this._barHoldStart||!this._barHoldTimer)return;const t=e.clientX-this._barHoldStart.x,i=e.clientY-this._barHoldStart.y;t*t+i*i>36&&(clearTimeout(this._barHoldTimer),this._barHoldTimer=null,this._barHoldStart=null)}_openPicker(e,t,i=null){if(this._pickerApplying)return;const r=this._chartPeriods[e]||[],a=this._planHourGroups(r).find(e=>e.entries.includes(r[t]));if(!a||!a.entries.some(e=>this._editablePeriod(e,a)))return;this._helpOpen&&this._closeHelp();const s=this._pickerRows(a);this._pickerTrigger=i,this._pickerBar={chartId:e,group:a,rows:s,selected:new Set(s.filter(e=>this._editablePeriod(e,a)).map(e=>this._periodIdentity(e)))},this._tooltipBar=null,clearTimeout(this._tooltipHideTimer),this._tooltipHideTimer=null,window.addEventListener("keydown",this._onPickerKeyDownBound),this.requestUpdate(),this.updateComplete?.then(()=>{this._pickerBar?.group===a&&this.renderRoot?.querySelector(".plan-picker-period:not([disabled])")?.focus()})}_closePicker(e=!0){const t=this._pickerTrigger;this._pickerTrigger=null,this._pickerBar=null,window.removeEventListener("keydown",this._onPickerKeyDownBound),this.requestUpdate(),e&&this.updateComplete?.then(()=>{this._pickerBar||t?.focus()})}_openHelp(e=null,t=null){this._helpOpen||(this._closePicker(),this._helpTopic=e,this._helpTrigger=t,this._helpOpen=!0,window.addEventListener("keydown",this._onHelpKeyDownBound),this.requestUpdate(),this.updateComplete.then(()=>{if(!this._helpOpen)return;const e=this.renderRoot?.querySelector?.(".vcc-help-overlay .vcc-help-close");e&&e.focus()}))}_closeHelp(e=!0){if(!this._helpOpen)return;this._helpOpen=!1,this._helpTopic=null;const t=this._helpTrigger;this._helpTrigger=null,window.removeEventListener("keydown",this._onHelpKeyDownBound),this.requestUpdate(),e&&this.updateComplete.then(()=>{if(this._helpOpen)return;const e=t?.isConnected?t:this.renderRoot?.querySelector?.(".help-btn");e&&e.focus()})}_onHelpKeyDown(e){this._helpOpen&&("Escape"===e.key||"Esc"===e.key?(e.preventDefault(),this._closeHelp()):"Tab"===e.key&&(e.preventDefault(),this.renderRoot?.querySelector?.(".vcc-help-overlay .vcc-help-close")?.focus()))}_startOfDay(e){const t=new Date(e);return t.setHours(0,0,0,0),t}_addPeriod(e,t,i){const r=new Date(e);return"hour"===t?r.setHours(r.getHours()+i):"day"===t?r.setDate(r.getDate()+i):"month"===t&&r.setMonth(r.getMonth()+i),r}_addCostRangePeriods(e,t,i){const r=new Date(e);return"week"===t?r.setDate(r.getDate()+7*i):"month"===t?r.setMonth(r.getMonth()+i):"year"===t?r.setFullYear(r.getFullYear()+i):r.setDate(r.getDate()+i),r}_getCurrentCostPeriodStart(e,t=new Date){if("week"===e){const e=this._startOfDay(t),i=(e.getDay()+6)%7;return e.setDate(e.getDate()-i),e}return"month"===e?new Date(t.getFullYear(),t.getMonth(),1):"year"===e?new Date(t.getFullYear(),0,1):this._startOfDay(t)}_getCostRangeWindow(e){const t=new Date,i=this._costRangeOffsets?.[e]??0,r=this._getCurrentCostPeriodStart(e,t),a=this._addCostRangePeriods(r,e,i),s=this._addCostRangePeriods(a,e,1);return{start:a,end:0===i?t:s,queryStart:this._addPeriod(a,ai[e].period,-1),period:ai[e].period,range:e,offset:i}}_costRefreshBucket(e){const t=new Date;return(this._costRangeOffsets?.[e]??0)<0?"archive":"year"===e?`${t.getFullYear()}-${t.getMonth()}`:"month"===e||"week"===e?t.toISOString().slice(0,10):`${t.toISOString().slice(0,13)}:${Math.floor(t.getMinutes()/5)}`}_costStatsKey(e){const t="energy"===this._costMode?[this._eid("sensor","grid_energy_import"),this._eid("sensor","grid_energy_export")]:[this._eid("sensor","grid_energy_cost"),this._eid("sensor","grid_energy_revenue")],i=this._getCostRangeWindow(e),r=0===i.offset?"current":i.end.getTime();return`${this._costMode}|${e}|${i.period}|${i.offset}|${i.start.getTime()}|${r}|${this._costRefreshBucket(e)}|${t.join(",")}`}_setCostRange(e){if(ai[e]){if(this._costRange===e){if(0===(this._costRangeOffsets?.[e]??0))return;return this._costRangeOffsets={...this._costRangeOffsets,[e]:0},this._costStatsState={status:"idle",key:null,points:[],error:null},void this.requestUpdate()}this._costRange=e,this._costRangeOffsets={...this._costRangeOffsets,[e]:0},this._costStatsState={status:"idle",key:null,points:[],error:null},this.requestUpdate()}}_setCostMode(e){this._costMode!==e&&(this._costMode=e,this._costStatsState={status:"idle",key:null,points:[],error:null},this.requestUpdate())}_shiftCostPeriod(e){const t=ai[this._costRange]?this._costRange:"day",i=this._costRangeOffsets?.[t]??0,r=Math.min(0,i+e);r!==i&&(this._costRangeOffsets={...this._costRangeOffsets,[t]:r},this._costStatsState={status:"idle",key:null,points:[],error:null},this.requestUpdate())}_formatCostPeriodLabel(e){const t=this._getCostRangeWindow(e),i=t.start;if("year"===e)return i.toLocaleDateString(void 0,{year:"numeric"});if("month"===e)return i.toLocaleDateString(void 0,{month:"long",year:"numeric"});if("week"===e){const e=this._addPeriod(t.start,"day",6);return`${this._formatCostDayMonth(t.start)} - ${this._formatCostDayMonth(e)}, ${e.getFullYear()}`}return`${i.toLocaleDateString(void 0,{weekday:"short"})}, ${this._formatCostDayMonth(i)} ${i.getFullYear()}`}_formatCostDayMonth(e){const t=e.toLocaleDateString(void 0,{month:"long"});return`${e.getDate()}. ${t}`}_refreshCostStats(){this._costStatsState={status:"idle",key:null,points:[],error:null},this.requestUpdate()}_ensureCostStatsLoaded(){const e=ai[this._costRange]?this._costRange:"day",t=this._costStatsKey(e);if(this._costStatsState.key===t&&"idle"!==this._costStatsState.status)return;const i=this._getCostRangeWindow(e),r="energy"===this._costMode,a=r?this._eid("sensor","grid_energy_import"):this._eid("sensor","grid_energy_cost"),s=r?this._eid("sensor","grid_energy_export"):this._eid("sensor","grid_energy_revenue"),n={status:"loading",key:t,points:[],error:null};this._costStatsState=n,"history"===this._tooltipBar?.chartId&&(this._tooltipBar=null),this.requestUpdate();const o={type:"recorder/statistics_during_period",statistic_ids:[a,s],start_time:i.queryStart.toISOString(),end_time:i.end.toISOString(),period:i.period};this._callWS({...o,types:["change","sum"]}).catch(()=>this._costStatsState===n&&this._callWS({...o,types:["sum"]})).then(e=>{if(this._costStatsState!==n)return;const r=this._buildCostPoints(e||{},a,s,i);this._costStatsState={status:r.length>0?"ready":"empty",key:t,points:r,error:null},this.requestUpdate()}).catch(()=>{this._costStatsState===n&&(this._costStatsState={status:"error",key:t,points:[],error:"Unable to load cost statistics."},this.requestUpdate())})}_statTimeMs(e){const t=e?.start;if("number"==typeof t)return t;const i=Date.parse(t);return Number.isFinite(i)?i:null}_numberOrNull(e){const t=Number(e);return Number.isFinite(t)?t:null}_buildDeltaMap(e=[],t){const i=new Map;let r=null;const a=[...e].map(e=>({row:e,startMs:this._statTimeMs(e)})).filter(e=>null!==e.startMs).sort((e,t)=>e.startMs-t.startMs);for(const{row:e,startMs:s}of a){const a=this._numberOrNull(e.sum);let n=this._numberOrNull(e.change);null===n&&null!==a&&null!==r&&(n=Math.max(0,a-r)),null!==a&&(r=a),s<t.start.getTime()||s>=t.end.getTime()||null!==n&&i.set(s,Math.max(0,n))}return i}_buildCostPoints(e,t,i,r){const a=this._buildDeltaMap(e[t]||[],r),s=this._buildDeltaMap(e[i]||[],r),n=[...new Set([...a.keys(),...s.keys()])].sort((e,t)=>e-t);return n.map(e=>{const t=a.get(e)??0,i=s.get(e)??0;return{startMs:e,label:this._formatCostBucketLabel(e,r.period,r.range),cost:t,revenue:i,net:i-t}})}_formatCostBucketLabel(e,t,i){const r=new Date(e);return"hour"===t?String(r.getHours()).padStart(2,"0"):"month"===t?r.toLocaleDateString(void 0,{month:"short"}):"month"===i?String(r.getDate()):r.toLocaleDateString(void 0,{month:"short",day:"numeric"})}_formatMoney(e,t=2){return`${(Number(e)||0).toFixed(t)} EUR`}_formatSignedMoney(e){const t=Number(e)||0;return`${t>0?"+":""}${t.toFixed(2)} EUR`}_formatEnergy(e,t=2){return`${(Number(e)||0).toFixed(t)} kWh`}_formatSignedEnergy(e){const t=Number(e)||0;return`${t>0?"+":""}${t.toFixed(2)} kWh`}_renderCostChart(e){if(!e.length)return null;const t="energy"===this._costMode,i=t?"kWh":"EUR",r=t?"import":"cost",a=t?"export":"revenue",s=640,n=54,o=242,l=Math.max(.01,...e.flatMap(e=>[e.cost,e.revenue])),c=1.15*l,d=562/e.length,h=Math.min(4,Math.max(1.5,.08*d)),p=Math.max(1.5,Math.min(18,(d-3*h)/2)),u=e=>278-e/c*o,g=Array.from({length:5},(e,t)=>{const i=c*t/4;return{val:i,y:u(i)}}),m=ai[this._costRange]?this._costRange:"day",v="day"===m?2:Math.max(1,Math.ceil(e.length/8));return L`
      <svg class="cost-chart" viewBox="0 0 ${s} ${320}" preserveAspectRatio="xMidYMid meet">
        ${g.map(e=>L`
          <line x1="${n}" y1="${e.y}" x2="${616}" y2="${e.y}"
            stroke="var(--vcc-border, #e0e0e0)" stroke-width="0.5"
            stroke-dasharray="${0===e.val?"none":"4,3"}" />
          <text x="${47}" y="${e.y+3.5}" text-anchor="end"
            class="cost-axis-label">${t?this._formatEnergy(e.val,e.val>=10?0:1).replace(" kWh",""):this._formatMoney(e.val,e.val>=10?0:1).replace(" EUR","")}</text>
        `)}

        ${e.map((t,i)=>{const r=n+i*d+d/2,a=278-u(t.cost),s=278-u(t.revenue);return L`
            <g class="cost-bar-group" @click=${e=>this._onBarClick(e,"history",i)}>
              <rect x="${r-p-h/2}" y="${u(t.cost)}"
                width="${p}" height="${Math.max(1,a)}"
                fill="var(--vcc-error, #f44336)" opacity="0.72" rx="1.5" />
              <rect x="${r+h/2}" y="${u(t.revenue)}"
                width="${p}" height="${Math.max(1,s)}"
                fill="var(--vcc-success, #4caf50)" opacity="0.78" rx="1.5" />
            </g>
            ${"day"===m&&new Date(t.startMs).getHours()%v===0||"day"!==m&&(i%v===0||i===e.length-1)?L`
              <text x="${r}" y="${310}" text-anchor="middle"
                class="cost-axis-label">${t.label}</text>
            `:j}
          `})}

        <text x="${54}" y="${22}" text-anchor="end"
          class="cost-axis-unit">${i}</text>

        ${(()=>{if(!this._tooltipBar||"history"!==this._tooltipBar.chartId)return j;const{index:i}=this._tooltipBar;if(i<0||i>=e.length)return j;const s=e[i],o=n+i*d+d/2,l=120;let c=Math.min(u(s.cost),u(s.revenue))-52-8;c<2&&(c=Math.max(u(s.cost),u(s.revenue))+Math.max(278-u(s.cost),278-u(s.revenue))+8);let h=o-60;h=Math.max(n,Math.min(h,496));const p=t?this._formatEnergy(s.cost):this._formatMoney(s.cost),g=t?this._formatEnergy(s.revenue):this._formatMoney(s.revenue),v="hour"===ai[m]?.period?`${s.label}:00`:s.label;return L`
            <g class="cost-bar-tooltip">
              <rect x="${h}" y="${c}" width="${l}" height="${52}" rx="5"
                fill="var(--vcc-card-bg, var(--card-background-color, #fff))"
                fill-opacity="0.95"
                stroke="var(--vcc-border, #e0e0e0)" stroke-width="0.8" />
              <text x="${h+60}" y="${c+15}" text-anchor="middle"
                class="cost-tooltip-time">${v}</text>
              <text x="${h+60}" y="${c+31}" text-anchor="middle"
                class="cost-tooltip-cost">${r}: ${p}</text>
              <text x="${h+60}" y="${c+47}" text-anchor="middle"
                class="cost-tooltip-revenue">${a}: ${g}</text>
            </g>
          `})()}
      </svg>
    `}_renderCostSummary(e){const t=e.reduce((e,t)=>e+t.cost,0),i=e.reduce((e,t)=>e+t.revenue,0),r=i-t,a="energy"===this._costMode,s=a?"Export":"Revenue";return z`
      <div class="cost-summary">
        <div class="cost-summary-item cost">
          <span>${a?"Import":"Cost"}</span>
          <strong>${a?this._formatEnergy(t):this._formatMoney(t)}</strong>
        </div>
        <div class="cost-summary-item revenue">
          <span>${s}</span>
          <strong>${a?this._formatEnergy(i):this._formatMoney(i)}</strong>
        </div>
        <div class="cost-summary-item ${r>=0?"positive":"negative"}">
          <span>${"Net"}</span>
          <strong>${a?this._formatSignedEnergy(r):this._formatSignedMoney(r)}</strong>
        </div>
      </div>
    `}_renderHistoryView(){const e="energy"===this._costMode,t=z`
      <div class="cost-mode-group">
        <button
          class="cost-mode-btn ${e?"":"active"}"
          @click=${()=>this._setCostMode("cost")}
          title="Cost / Revenue in EUR"
        >
          <ha-icon icon="mdi:currency-eur"></ha-icon>
          <span>EUR</span>
        </button>
        <button
          class="cost-mode-btn ${e?"active":""}"
          @click=${()=>this._setCostMode("energy")}
          title="Import / Export in kWh"
        >
          <ha-icon icon="mdi:transmission-tower"></ha-icon>
          <span>kWh</span>
        </button>
      </div>`,i=e?this._state("sensor","grid_energy_import"):this._state("sensor","grid_energy_cost"),r=e?this._state("sensor","grid_energy_export"):this._state("sensor","grid_energy_revenue");if(!i||!r){this._costStatsState={status:"idle",key:null,points:[],error:null};return z`
        ${t}
        <div class="warning">
          <ha-icon icon="mdi:alert-outline"></ha-icon>
          <span>${e?"Grid energy import and export sensors are not available for this entity prefix.":"Grid energy cost and revenue sensors are not available for this entity prefix."}</span>
        </div>`}const a=ai[this._costRange]?this._costRange:"day";this._ensureCostStatsLoaded();const s=this._costStatsState,n=s.points||[],o=this._costRangeOffsets?.[a]??0,l=this._formatCostPeriodLabel(a),c=e?"Import":"Cost",d=e?"Export":"Revenue";return z`
      <div class="history-container">
        <div class="history-toolbar">
          ${t}
          <div class="cost-range-group">
            ${Object.entries(ai).map(([e,t])=>z`
              <button
                class="cost-range-btn ${a===e?"active":""}"
                @click=${()=>this._setCostRange(e)}
                title=${t.label}
              >
                <ha-icon .icon=${t.icon}></ha-icon>
                <span>${t.label}</span>
              </button>
            `)}
          </div>
          <div class="cost-period-nav">
            <button
              class="cost-period-btn"
              @click=${()=>this._shiftCostPeriod(-1)}
              title="Previous ${ai[a].label.toLowerCase()}"
            >
              <ha-icon icon="mdi:chevron-left"></ha-icon>
            </button>
            <div class="cost-period-label">${l}</div>
            <button
              class="cost-period-btn"
              ?disabled=${0===o}
              @click=${()=>this._shiftCostPeriod(1)}
              title="Next ${ai[a].label.toLowerCase()}"
            >
              <ha-icon icon="mdi:chevron-right"></ha-icon>
            </button>
            <button class="cost-refresh-btn"
              @click=${()=>this._refreshCostStats()}
              title="Refresh statistics">
              <ha-icon icon="mdi:refresh"></ha-icon>
            </button>
          </div>
        </div>

        ${"loading"===s.status?z`
          <div class="cost-loading">
            <ha-icon icon="mdi:chart-bar"></ha-icon>
            <span>Loading statistics...</span>
          </div>
        `:j}

        ${"error"===s.status?z`
          <div class="warning">
            <ha-icon icon="mdi:alert-outline"></ha-icon>
            <span>${s.error||"Unable to load cost statistics."}</span>
          </div>
        `:j}

        ${"empty"===s.status?z`
          <div class="warning">
            <ha-icon icon="mdi:alert-outline"></ha-icon>
            <span>No ${e?"energy":"cost"} statistics are available for this range. Check that recorder includes these sensors and has enough statistics data.</span>
          </div>
        `:j}

        ${"ready"===s.status?z`
          ${this._renderCostSummary(n)}
          ${this._renderCostChart(n)}
          <div class="plan-legend">
            <div class="plan-legend-item">
              <span class="plan-legend-dot" style="background: var(--vcc-error)"></span>
              <span>${c}</span>
            </div>
            <div class="plan-legend-item">
              <span class="plan-legend-dot" style="background: var(--vcc-success)"></span>
              <span>${d}</span>
            </div>
          </div>
        `:j}
      </div>`}_renderPlanView(){return z`
      <div class="plan-container">
        ${this._renderPlanTabs()}
        ${"auto"===this._planPage?this._renderAutoPlanPage():this._renderFixedPlanPage(this._fixedPlanNumber)}
      </div>`}_fixedPlansWarning(){return this._state("sensor","fixed_plans")?null:(this._warnedMissingFixedPlans||(this._warnedMissingFixedPlans=!0,console.warn(`[victron-charge-controller-card] no entity matching ${this._eid("sensor","fixed_plans")} found — the integration may be older than the card, or the entity is missing. Update/restart Home Assistant so card and integration match.`)),`Check *${this.config.entity_prefix}_fixed_plans. Update or restart Home Assistant so the integration matches the card.`)}_openPlanPage(e){this._closePicker(),this._chartPeriods={},this._planPage=e,this._planNameEditing=!1,this._planNameDraft="","number"==typeof e&&(this._fixedPlanNumber=e),this._syncPolling(),this.requestUpdate()}_openNewFixedPlan(e){const t=this._nextFixedPlanNumber(e);null!=t&&this._openPlanPage(t)}_renderPlanTabs(){const{plans:e,active:t}=this._getFixedPlans(),i=Object.keys(e).map(Number).sort((e,t)=>e-t),r=this._planPage;return z`
      <div class="plan-page-tabs">
        <button
          class="plan-page-btn ${"auto"===r?"active":""}"
          @click=${()=>this._openPlanPage("auto")}
          title="Auto-planned hours"
        >
          <ha-icon icon="mdi:auto-fix"></ha-icon>
          <span>Auto</span>
        </button>
        ${i.map(i=>z`
          <div
            class="plan-page-btn ${r===i?"active":""}"
            role="button"
            tabindex="0"
            @click=${()=>this._openPlanPage(i)}
            @keydown=${e=>{"Enter"!==e.key&&" "!==e.key||(e.preventDefault(),this._openPlanPage(i))}}
            title=${e[i].name?`Fixed plan ${i}: "${e[i].name}"`:`Fixed plan ${i}`}
          >
            <span class="plan-tab-select">${e[i].name||i}</span>
            <span
              class="plan-tab-check ${t===i?"checked":""}"
              title=${t===i?"Plan is active":"Plan is inactive"}
            >
              <ha-icon .icon=${t===i?"mdi:check-circle":"mdi:check-circle-outline"}></ha-icon>
            </span>
          </div>
        `)}
        <button
          class="plan-page-btn plan-tab-add"
          @click=${()=>this._openNewFixedPlan(e)}
          title="New fixed plan"
        >+</button>
      </div>`}_renderFixedPlanPage(e){const{plans:t,active:i}=this._getFixedPlans(),r=t[e]||{charge_hours:[],discharge_hours:[],pv_charge_hours:[],name:""},a=i===e,s=this._planNameEditing?z`
      <div class="fixed-plan-title-row">
        <input
          class="plan-name-input"
          type="text"
          maxlength="10"
          .value=${this._planNameDraft}
          placeholder="Plan name"
          @input=${e=>{this._planNameDraft=e.target.value}}
          @keydown=${t=>{"Enter"===t.key?(t.preventDefault(),this._confirmFixedPlanRename(e)):"Escape"===t.key&&(t.preventDefault(),this._cancelFixedPlanRename())}}
        >
        <button
          class="plan-name-confirm"
          @click=${()=>this._confirmFixedPlanRename(e)}
          title="Save name"
        >
          <ha-icon icon="mdi:check"></ha-icon>
        </button>
        <button
          class="plan-name-cancel"
          @click=${()=>this._cancelFixedPlanRename()}
          title="Cancel"
        >
          <ha-icon icon="mdi:close"></ha-icon>
        </button>
      </div>
    `:z`
      <div class="fixed-plan-title-row">
        <span class="fixed-plan-title">${this._fixedPlanDisplayName(e,r)}</span>
        <button
          class="plan-name-pen"
          @click=${()=>this._beginFixedPlanRename(e)}
          title="Rename plan"
        >
          <ha-icon icon="mdi:pencil-outline"></ha-icon>
        </button>
      </div>
    `;return z`
      <div class="fixed-plan-editor">
        <div class="fixed-plan-header">
          ${s}
          <div class="fixed-plan-actions">
            <button
              class="fixed-plan-activate ${a?"checked":""}"
              @click=${()=>this._activateFixedPlan(e,a)}
              title=${a?"Deactivate plan":"Activate plan"}
            >
              <ha-icon .icon=${a?"mdi:check-circle":"mdi:check-circle-outline"}></ha-icon>
              <span>${a?"Active":"Inactive"}</span>
            </button>
            <button
              class="fixed-plan-remove"
              @click=${()=>this._removeFixedPlan(e)}
              title="Delete plan"
            >
              <ha-icon icon="mdi:trash-can-outline"></ha-icon>
            </button>
          </div>
        </div>
        <div class="fixed-plan-hint">
          ${a?Yt:"Activate to replace matching hours in today’s and tomorrow’s schedule."}
        </div>
        <div class="blocked-group">
          <span class="blocked-label">Charging</span>
          ${this._renderHourChips({selected:r.charge_hours,activeClass:"charge",onClick:t=>this._toggleFixedPlanHour(e,t,"charge",r.charge_hours)})}
        </div>
        <div class="blocked-group">
          <span class="blocked-label">PV Charging</span>
          ${this._renderHourChips({selected:r.pv_charge_hours,activeClass:"pv",onClick:t=>this._toggleFixedPlanHour(e,t,"pv_charge",r.pv_charge_hours)})}
        </div>
        <div class="blocked-group">
          <span class="blocked-label">Discharging</span>
          ${this._renderHourChips({selected:r.discharge_hours,activeClass:"discharge",onClick:t=>this._toggleFixedPlanHour(e,t,"discharge",r.discharge_hours)})}
        </div>
      </div>`}_setPlanChartMode(e){("pv"!==e||this._solarForecast.usable)&&e!==this._planChartMode&&(this._finishThresholdDrag(!1),this._onBarPointerUp(),this._barLongPressFired=!1,this._closePicker(),clearTimeout(this._tooltipHideTimer),this._tooltipHideTimer=null,this._tooltipBar=null,this._planChartMode=e,this._chartPeriods={},this.requestUpdate())}_renderAutoPlanPage(){this._chartPeriods={};const e=this._solarForecast;return z`
      ${this._renderPlanControls()}
      <div class="forecast-mode-row">
        <ha-icon icon="mdi:currency-eur" title="Price" role="img" aria-label="Price"></ha-icon>
        <ha-switch aria-label="PV forecast view" aria-describedby="forecast-status"
          .checked=${"pv"===this._planChartMode} .disabled=${!e.usable}
          @change=${e=>this._setPlanChartMode(e.target.checked?"pv":"price")}></ha-switch>
        <ha-icon icon="mdi:solar-power" title="PV forecast" role="img" aria-label="PV forecast"></ha-icon>
        <span id="forecast-status" class="forecast-status" role="status">${e.usable?"":String(e.reason).replaceAll("_"," ")}</span>
      </div>
      ${"pv"===this._planChartMode&&e.usable?this._renderSolarForecast():this._renderAutoPlanContent()}
    `}_renderSolarForecast(){const e=this._solarForecast,t=this._state("sensor","charge_plan")?.attributes?.plan,i=function(e,t=[]){t=Dt(t);const i=At("en-GB",{timeZone:e.time_zone,hour:"2-digit",hourCycle:"h23",timeZoneName:"longOffset"}),r=At("en-GB",{timeZone:e.time_zone,minute:"2-digit"}),a=e.days.map(a=>{const s=new Map(t.filter(e=>e.date===a.date).map(e=>[Number(e.hour),e]));let n,o=[];for(let t=a.start;t<a.end;t+=6e4){const l=i.format(t),c=Math.min(t+6e4,a.end);if(l===n)o.at(-1).end=c;else{const i=Mt(t,e.time_zone),n=s.get(i);o.push({...n,date:a.date,start:t,end:c,hour:i,minute:Number(r.format(t)),price:St(n?.price)?n.price:null})}n=l}const l=t.filter(e=>Number.isFinite(e.start)&&e.end>e.start&&e.start<a.end&&e.end>a.start);if(t.some(e=>Number.isFinite(e.start))){const t=[...new Set([a.start,a.end,...l.flatMap(e=>[Math.max(a.start,e.start),Math.min(a.end,e.end)]),...o.map(e=>e.start).filter(e=>!l.some(t=>t.start<e&&e<t.end))])].sort((e,t)=>e-t);o=t.slice(0,-1).map((i,s)=>{const n=l.find(e=>e.start<=i&&i<e.end);return{...n,date:a.date,start:i,end:t[s+1],hour:Mt(i,e.time_zone),minute:Number(r.format(i)),price:n?.price??null}})}const c=e.intervals.filter(e=>e.start<a.end&&e.end>a.start).map(e=>({...e,start:Math.max(a.start,e.start),end:Math.min(a.end,e.end)})),d=[...new Set([a.start,a.end,...o.flatMap(e=>[e.start,e.end]),...c.flatMap(e=>[e.start,e.end])])].sort((e,t)=>e-t),h=d.slice(0,-1).map((e,t)=>{const i=c.find(t=>t.start<=e&&t.end>e),r=o.findIndex(t=>t.start<=e&&e<t.end);return{start:e,end:d[t+1],hourIndex:r,price:o[r].price,pv_estimate:i?.pv_estimate??null,pv_estimate10:i?.pv_estimate10??null}}),p=e=>c.length&&c.every(t=>St(t[e]))?c.reduce((t,i)=>t+i[e]*(i.end-i.start)/kt,0):null;return{...a,hours:o,intervals:c,slots:h,pvKwh:p("pv_estimate"),pv10Kwh:p("pv_estimate10")}}),s=a.flatMap(e=>e.hours.map(e=>e.price)).filter(St),n=Math.min(0,...s),o=Math.max(0,...s),l=.1*(o-n||1),c=Math.max(1,...a.flatMap(e=>e.intervals.flatMap(e=>[e.pv_estimate,e.pv_estimate10??0])));return{days:a,priceMin:n<0?n-l:0,priceMax:Math.max(o,-n)+l,pvMax:1.1*c}}(e,this._enrichPlanDisplayState(Array.isArray(t)?t:[]));return z`
      <div class="plan-chart-container">
        ${i.days.map((t,r)=>z`
          <div class="plan-chart-label">
            <span>${0===r?"Today":"Tomorrow"} <span class="plan-chart-date">${t.date}</span></span>
            <span class="plan-pv-totals">PV 10%: ${null===t.pv10Kwh?"unavailable":this._formatEnergy(t.pv10Kwh,1)} - PV: ${null===t.pvKwh?"unavailable":this._formatEnergy(t.pvKwh,1)}</span>
            ${0===r?this._renderPlanLegendButton():j}
          </div>
          ${t.hours.every(e=>null===e.price)?z`<div class="forecast-status">Prices not yet available</div>`:j}
          ${this._renderSolarChart(t,i,e.time_zone)}
        `)}
        ${this._renderPlanLegendDialog(z`
          <span class="plan-legend-item"><span class="plan-legend-dot" style="background:#fff59d"></span>PV estimate</span>
          <span class="plan-legend-item"><span class="plan-legend-dot" style="background:#fbc02d"></span>PV lower estimate (10%)</span>
        `)}
        <div class="forecast-status">${e.time_zone}${Number.isFinite(Date.parse(e.source_updated_at))?` · Forecast updated: ${Tt(Date.parse(e.source_updated_at),e.time_zone)}`:""}</div>
      </div>`}_renderSolarChart(e,t,i){const r=50,a=550,s=38,n=240,o=Date.now(),l=`solar-${e.date}`;this._chartPeriods[l]=e.hours;const c=this._planHourGroups(e.hours),d=t=>r+(t-e.start)/(e.end-e.start)*500,h=e=>n-(e-t.priceMin)/(t.priceMax-t.priceMin)*202,p=h(0),u=e=>h(e/t.pvMax*t.priceMax),g=t=>e.slots.filter(e=>e.start<t.end&&e.end>t.start).map(e=>`${Tt(e.start,i)}–${Tt(e.end,i)} · Price: ${null===e.price?"unavailable":`${e.price.toFixed(2)} ct/kWh`} · PV: ${null===e.pv_estimate?"unavailable":`${e.pv_estimate.toFixed(2)} kW`} · Lower: ${null===e.pv_estimate10?"unavailable":`${e.pv_estimate10.toFixed(2)} kW`}`);return z`
      <svg class="plan-chart solar-chart" viewBox=${"0 0 600 280"} role="group" aria-label=${`PV forecast and prices for ${e.date}, ${i}`}>
        ${[0,1,2,3,4].map(e=>{const i=n-e/4*202,s=t.priceMin+e/4*(t.priceMax-t.priceMin);return L`
            <line x1=${r} x2=${a} y1=${i} y2=${i} stroke="var(--vcc-border, #ddd)" stroke-width="0.5" />
            <text x=${44} y=${i+4} text-anchor="end" class="plan-axis-label">${s.toFixed(1)}</text>
            <text x=${556} y=${i+4} class="plan-axis-label">${(s/t.priceMax*t.pvMax).toFixed(1)}</text>`})}
        <line x1=${r} x2=${a} y1=${p} y2=${p} stroke="var(--vcc-text-secondary, #888)" stroke-width="1" />
        <text x=${r} y="22" class="plan-axis-unit">ct/kWh</text>
        <text x=${a} y="22" text-anchor="end" class="plan-axis-unit">kW</text>
        ${this._renderPlanPatterns()}
        ${e.hours.map(e=>this._renderPlanBar(e,{...this._planBarGeometry(e,d(e.start),d(e.end)-d(e.start)),colX:d(e.start),colW:d(e.end)-d(e.start),padT:s,plotH:202,barY:Math.min(p,h(e.price)),barH:null===e.price?0:Math.abs(h(e.price)-p)||1,isPast:e.end<=o,isCurrent:e.start<=o&&o<e.end}))}
        ${Et(e.intervals,"pv_estimate",d,u,p).map(e=>L`<path d=${e} fill="#fff59d" fill-opacity="0.3" stroke="#f9d95b" stroke-width="1.5" />`)}
        ${Et(e.intervals,"pv_estimate10",d,u,p).map(e=>L`<path d=${e} fill="#fbc02d" fill-opacity="0.35" stroke="#e0a800" stroke-width="1.5" />`)}
        ${c.filter(e=>e.hour%2==0||e.start<=o&&o<e.end).map(e=>L`
          <text x=${(d(e.start)+d(e.end))/2} y="260" text-anchor="middle"
            class="plan-axis-label ${e.start<=o&&o<e.end?"plan-current-hour":""}">${String(e.hour).padStart(2,"0")}</text>`)}
        ${c.map(e=>this._renderHourTarget(e,l,{x:d(e.start),width:d(e.end)-d(e.start),top:s,height:202},g(e)))}
        ${this._renderHourTooltip(l,c,g)}
      </svg>
    `}_priceChartData(){const{plan:e,price_formula_configured:t}=this._state("sensor","charge_plan")?.attributes??{};if(!Array.isArray(e)||0===e.length)return null;const[i,r]=[...new Set(e.map(e=>e.date))].sort(),a=e.filter(e=>e.date===i),s=r?e.filter(e=>e.date===r):[],n=!0===t,o=n?[{direction:"charge",label:"Import · Charging",unavailable:"Import prices unavailable",priceKey:"import_price"},{direction:"discharge",label:"Export · Discharging",unavailable:"Export prices unavailable",priceKey:"export_price"}]:[{priceKey:"price"}],l=[...a,...s];return{todayDate:i,tomorrowDate:r,today:a,tomorrow:s,directional:n,plots:o.map(e=>{const t=l.map(t=>t[e.priceKey]).filter(Number.isFinite);return{...e,scale:this._priceChartScale(t)}})}}_priceChartScale(e){if(!e.length)return null;const t=Math.min(...e),i=Math.max(...e),r=i-t||1;return{scaleMin:Math.min(-1,t),scaleMax:Math.max(1,Math.ceil(i+.1*r))}}_renderPriceDay(e,t,{plots:i,directional:r},a){const s=i.map(t=>e.some(e=>Number.isFinite(e[t.priceKey])));return s.some(Boolean)?r?z`<div class="plan-price-plots">
      ${i.map((i,r)=>z`<div role="group" aria-label=${i.label}>
        <div class="plan-price-plot-title">${i.label}</div>
        ${s[r]?j:z`<div class="forecast-status">${i.unavailable}</div>`}
        ${this._renderPriceChart(e,{...i,...a,chartId:`${t}-${i.direction}`})}
      </div>`)}
    </div>`:this._renderPriceChart(e,{...i[0],...a,chartId:t}):null}_renderAutoPlanContent(){const e=this._syncThresholdContext(),t=this._priceCutoffs(e,!0),i=this._priceChartData();if(!i)return z`
        <div class="warning">
          <ha-icon icon="mdi:alert-outline"></ha-icon>
          <span>No charge plan data available.</span>
        </div>`;const{todayDate:r,tomorrowDate:a,today:s,tomorrow:n}=i,o=this._currentPricesLabel(),l=this._enrichPlanDisplayState(s),c=this._enrichPlanDisplayState(n),{chargeThreshold:d,dischargeThreshold:h}=t,p={...t,thresholdContext:e},u=this._renderPriceDay(l,"today",i,p),g=this._renderPriceDay(c,"tomorrow",i,p);return u||g?z`
      <div class="plan-chart-container">
        <div class="plan-toolbar">
          <div class="plan-toolbar-left">
            <div class="plan-current-price">
              <ha-icon icon="mdi:currency-eur"></ha-icon>
              <span><strong>${o}</strong></span>
            </div>
          </div>
          <div class="plan-toolbar-right">
            ${(()=>{const e=this._state("sensor","last_schedule_update");if(!e||"unknown"===e.state||"unavailable"===e.state)return j;const t=new Date(e.state);if(isNaN(t.getTime()))return j;const i=Date.now()-t.getTime(),r=Math.floor(i/6e4);let a;if(r<1)a="just now";else if(r<60)a=`${r} min ago`;else{a=`${Math.floor(r/60)}h ${r%60}m ago`}return z`<span class="plan-last-update">Updated: ${a}</span>`})()}
            <button class="action-btn plan-recalc-btn"
              @click=${()=>this._pressButton("recalculate_schedule")}>
              <ha-icon icon="mdi:refresh"></ha-icon>
              Recalculate
            </button>
          </div>
        </div>

        <div class="plan-chart-label">
          ${u?z`<span>Today <span class="plan-chart-date">${r}</span></span>`:z`<span class="plan-chart-label-muted">Today — prices unavailable</span>`}
          ${this._renderPlanLegendButton()}
        </div>
        ${u}

        ${g?z`
          <div class="plan-chart-label"><span>Tomorrow <span class="plan-chart-date">${a}</span></span></div>
          ${g}
        `:z`
          <div class="plan-chart-label plan-chart-label-muted">Tomorrow — prices not yet available</div>
        `}

        ${this._renderPlanLegendDialog(z`
          ${null!==d?z`
            <div class="plan-legend-item">
              <span class="plan-legend-line" style="border-color: var(--vcc-success)"></span>
              <span>${e.relative?"Charge Cutoff":"Charge Threshold"}</span>
            </div>
          `:j}
          ${null!==h?z`
            <div class="plan-legend-item">
              <span class="plan-legend-line" style="border-color: var(--vcc-warning)"></span>
              <span>${e.relative?"Discharge Cutoff":"Discharge Threshold"}</span>
            </div>
          `:j}
        `)}
      </div>`:z`
        <div class="warning">
          <ha-icon icon="mdi:alert-outline"></ha-icon>
          <span>No EPEX price data available.</span>
        </div>`}_currentServiceError(){if(!this._lastServiceError)return null;const e=this._lastServiceError.ts+6e3-Date.now();return e<=0?this.renderRoot?.querySelector?.(".message-dialog")?.open||(this._lastServiceError=null):this.isConnected&&!this._serviceErrorTimer&&(this._serviceErrorTimer=setTimeout(()=>{this._serviceErrorTimer=null,this.requestUpdate()},e)),this._lastServiceError?.message}_headerState(e,t){const i=this._gxMessages(),{errors:r,warnings:a}=i,s=this._currentServiceError();if(s&&r.push(["Service call failed",s]),!e&&"diagnostics"!==t)return r.push(["Victron Charge Control entities not found",`Check entity prefix: ${this.config.entity_prefix}`]),{messages:i};const n="plan"===t&&this._fixedPlansWarning();n&&a.push(["Fixed-plan data not found",n]);const o=this._state("sensor","desired_action"),l=Object.hasOwn(Ut,o?.state)?o.state:"unavailable",c=["auto","manual"].includes(e?.state)?o?.attributes:void 0,d=c?.soc_recovery_target,h=qt.get(c?.soc_recovery_pause_reason);let p;if(h){const e=Number.isFinite(d)?` to ${d}%`:"";a.push([`SOC recovery${e} paused`,h])}else Number.isFinite(d)&&("charge"===l?p=`${d}%`:"idle"===l&&a.push([`SOC recovery to ${d}%`,c.soc_recovery_paused_by_max_soc?"Paused by Max SOC":"Awaiting restart"]));const u=this._val("sensor","grid_feed_in_status"),g=Object.hasOwn(Bt,u)?u:"unavailable",m=["default","reduced"].includes(g),v=!["unavailable","blocked"].includes(l);return m||a.push(["Grid feed-in",Bt[g].label]),v||a.push(["Desired action",Ut[l].label]),{messages:i,chargingTarget:p,action:v?l:null,feedInStatus:m?g:null}}_renderHeaderStatus(e,t,{action:i,chargingTarget:r,feedInStatus:a,messages:s}){const n={settings:"mdi:battery-charging-wireless",overview:"mdi:view-dashboard",plan:"mdi:calendar",history:"mdi:chart-bar",diagnostics:"mdi:stethoscope"}[e],o=this._folds.header??!1,l=r?`Recovery ${r}`:Ut[i]?.label??"—",c=r?`SOC recovery charging to ${r}`:"Desired action";return z`
      <button class="header-title" type="button" aria-expanded=${o} aria-controls="status-details"
        aria-label=${`${t} · Controller status`} title="Controller status"
        @click=${()=>{this._folds.header=!this._folds.header,this.requestUpdate()}}>
        <ha-icon .icon=${n} aria-hidden="true"></ha-icon>
        <span>${t}</span>
        <ha-icon icon="mdi:chevron-down" aria-hidden="true"></ha-icon>
      </button>
      <div class="header-summary" role="status">
        ${s.off?z`<strong title="Control off">Off</strong>`:j}
        ${o||s.off||!i||"idle"===i?j:z`
          <strong data-action=${i} title=${c}>
            <ha-icon .icon=${Ut[i].icon} aria-hidden="true"></ha-icon>
            <span>${l}</span>
          </strong>`}
        ${o||"reduced"!==a?j:z`
          <strong data-feed-in="reduced" title="Reduced feed-in limit">
            <ha-icon icon="mdi:transmission-tower" aria-hidden="true"></ha-icon>
            <span>Reduced <span class="feed-word">feed-in </span>limit</span>
          </strong>`}
      </div>
      <dl id="status-details" ?hidden=${!o} aria-live="polite">
        <div>
          <dt>Desired action</dt>
          <dd data-action=${i??j} title=${r?c:j}>${l}</dd>
        </div>
        <div>
          <dt>Feed-in limit</dt>
          <dd data-feed-in=${a??j}>${Bt[a]?.label??"—"}</dd>
        </div>
      </dl>`}_messageIcon(e){return z`<ha-icon class=${e+"-icon"} icon=${"error"===e?"mdi:exclamation-thick":"mdi:alert"}
      aria-hidden="true"></ha-icon>`}_renderMessageButton({errors:e,warnings:t}){if(!e.length&&!t.length)return j;const i=[e.length&&`${e.length} error${1===e.length?"":"s"}`,t.length&&`${t.length} warning${1===t.length?"":"s"}`].filter(Boolean).join(", ");return z`
      <button class="message-button" type="button" aria-haspopup="dialog"
        aria-label=${`Show messages, ${i}`} title=${i}
        @click=${()=>this.renderRoot.querySelector(".message-dialog").showModal()}>
        ${e.length?this._messageIcon("error"):j}
        ${t.length?this._messageIcon("warning"):j}
      </button>`}_renderMessageDialog({errors:e,warnings:t,repair:i,blocked:r}){const a=(e,t,i)=>i.length?z`
      <section class="message-group">
        <h3>${t}${e} <span>${i.length}</span></h3>
        <ul>
          ${i.map(([e,t])=>z`<li><strong>${e}</strong><span>${t}</span></li>`)}
        </ul>
      </section>`:j;return z`
      <dialog class="message-dialog" aria-labelledby="message-title"
        @click=${e=>{e.target===e.currentTarget&&e.currentTarget.close()}}
        @close=${()=>{this.isConnected&&(this.requestUpdate(),this.updateComplete.then(()=>this.renderRoot.querySelector(".message-button, .help-btn")?.focus()))}}>
        <div class="vcc-help-dialog">
          <div class="vcc-help-header">
            <div>
              <h2 id="message-title">Controller messages</h2>
              ${r?z`<span class="control-blocked">Control blocked</span>`:j}
            </div>
            <button type="button" class="vcc-help-close" aria-label="Close messages" autofocus
              @click=${e=>e.currentTarget.closest("dialog").close()}>
              <ha-icon icon="mdi:close"></ha-icon>
            </button>
          </div>
          <div class="message-body" aria-live="polite">
            ${a("Errors",this._messageIcon("error"),e)}
            ${a("Warnings",this._messageIcon("warning"),t)}
            ${i?z`<a href="/config/repairs">${i}</a>`:j}
            ${e.length||t.length?j:z`<p>No current messages</p>`}
          </div>
        </div>
      </dialog>`}render(){if(this._chartPeriods={},!this.hass||!this.config)return j;this._syncThresholdContext(),this._clearStalePendings();const e=this._state("select","control_mode"),t=$t(this.config.view),i=this._headerState(e,t),r=t[0].toUpperCase()+t.slice(1);return z`
      <ha-card>
        <div class="vcc-header" data-view=${t}>
          ${this._renderHeaderStatus(t,r,i)}
          <div class="header-help">
            <span class="message-status" role="status">${this._renderMessageButton(i.messages)}</span>
            ${this._renderGxConnection()}
            <button
              class="help-btn"
              type="button"
              aria-label="Show help"
              title="Show help"
              aria-haspopup="dialog"
              @click=${e=>this._openHelp(null,e.currentTarget)}
            >
              <ha-icon icon="mdi:help-circle-outline"></ha-icon>
            </button>
          </div>
        </div>
        ${this._renderMessageDialog(i.messages)}
        <div class="card-content">
          ${e||"diagnostics"===t?"diagnostics"===t?this._renderDiagnosticsView():"overview"===t?this._renderOverviewView():"plan"===t?this._renderPlanView():"history"===t?this._renderHistoryView():this._renderControlsView():z`<div class="warning">Entities not found</div>`}
        </div>
      </ha-card>
      ${this._renderHelpDialog(t,r)}
      ${this._renderPlanPicker()}
    `}_diagnosticsAdmin(){const e=this.hass?.user;return e?.is_admin&&!1!==e.is_active}_renderDiagnosticsView(){return this._diagnosticsAdmin()?this._diagnostics&&!1!==this.hass.connected&&this._diagnostics.poller.connection===this.hass.connection?this._diagnostics.render():z`<p>Waiting for Home Assistant…</p>`:z`<p>Diagnostics requires administrator access.</p>`}_renderHelpDialog(e,t){if(!this._helpOpen)return j;const i=this._helpTopic,r=i?this._relativeAutoMode()&&ti[i.key]||ei[i.key]:null,a=r?"string"==typeof r[0]?[{heading:"How it works",items:r}]:r:Jt[e],s=i?["charge_price_threshold","discharge_price_threshold"].includes(i.key)?this._priceThresholdLabel(i.key.split("_")[0]):i.label:`Help – ${t}`,n=null!=i?.unit?this._sliderLimits(i.key):null;return z`
      <div
        class="vcc-help-overlay"
        role="presentation"
        @click=${e=>{e.target===e.currentTarget&&this._closeHelp()}}
      >
        <div class="vcc-help-dialog" role="dialog" aria-modal="true" aria-label=${s}>
          <div class="vcc-help-header">
            <span class="vcc-help-title">${s}</span>
            <button
              class="vcc-help-close"
              type="button"
              aria-label="Close help"
              @click=${()=>this._closeHelp()}
            >
              <ha-icon icon="mdi:close"></ha-icon>
            </button>
          </div>
          <div class="vcc-help-body">
            ${"target_setpoint"===i?.key?this._renderSetpoint({details:!0}):j}
            ${i?.source?z`<section class="vcc-help-section">
              <h4 class="vcc-help-heading">Power sensor</h4>
              <code>${i.source}</code>
            </section>`:j}
            ${n?z`
              <section class="vcc-help-section">
                <h4 class="vcc-help-heading">Allowed range</h4>
                <dl class="vcc-help-limits">
                  ${[["Minimum",n.min],["Maximum",n.max],["Step",n.step]].map(([e,t])=>z`
                    <div><dt>${e}</dt><dd>${t}${i.unit.trim()?` ${i.unit.trim()}`:""}</dd></div>
                  `)}
                </dl>
              </section>
            `:j}
            ${a.map(e=>z`
              <section class="vcc-help-section">
                <h4 class="vcc-help-heading">${e.heading}</h4>
                <ul class="vcc-help-list">
                  ${e.items.map(e=>Array.isArray(e)?z`<li>${e.map(e=>e.bold?z`<strong>${e.text}</strong>`:e.text)}</li>`:z`<li>${e}</li>`)}
                </ul>
              </section>
            `)}
          </div>
        </div>
      </div>
    `}static get styles(){return s`
      /* ── Custom properties ─────────────────────── */
      :host {
        --vcc-accent:   var(--primary-color, #03a9f4);
        --vcc-bg:       var(--card-background-color, #fff);
        --vcc-border:   var(--divider-color, #e0e0e0);
        --vcc-text:     var(--primary-text-color, #212121);
        --vcc-text2:    var(--secondary-text-color, #757575);
        --vcc-success:  var(--success-color, #4caf50);
        --vcc-warning:  #ff6600;
        --vcc-error:    var(--error-color, #f44336);
        --vcc-info:     var(--info-color, #2196f3);
        --vcc-disabled: var(--disabled-color, #bdbdbd);
        --vcc-blocked-charging:    var(--success-color, #2e7d32);
        --vcc-blocked-discharging: var(--vcc-warning);
        --vcc-blocked-both:        var(--error-color, #f44336);
        --vcc-pv-charge:           #ffb74d;
      }
      ha-card { overflow: hidden; }

      /* ── Header ────────────────────────────────── */
      .vcc-header {
        display: flex; flex-wrap: wrap; align-items: center; gap: 4px 6px;
        container: vcc-header / inline-size; padding: 12px 16px 0; color: var(--vcc-text);
      }
      .vcc-header ha-icon { display: flex; flex: none; }
      .header-title {
        display: flex; align-items: center; gap: 6px; min-height: 36px;
        padding: 0; border: 0; border-radius: 6px; background: none;
        color: inherit; font: inherit; font-weight: 500; cursor: pointer;
      }
      .header-title:hover { color: var(--vcc-accent); }
      .header-title ha-icon:first-child { color: var(--vcc-accent); --mdc-icon-size: 22px; margin-right: 2px; }
      .header-title ha-icon:last-child { color: var(--vcc-text2); --mdc-icon-size: 18px; }
      .header-title[aria-expanded="true"] ha-icon:last-child { transform: rotate(180deg); }

      /* Fit one or two active labels in the height of the title button. */
      .header-summary {
        container: vcc-summary / inline-size; flex: 1; min-width: 0;
        display: flex; align-items: center; justify-content: center; flex-wrap: wrap;
        gap: 0 12px; font-size: 13px; line-height: 18px;
      }
      .header-summary strong {
        display: flex; align-items: center; justify-content: center; gap: 5px;
        max-width: 100%; font-weight: 500; overflow-wrap: anywhere;
      }
      .header-summary ha-icon { --mdc-icon-size: 16px; }
      .vcc-header [data-action="charge"] { color: color-mix(in srgb, var(--vcc-success) 68%, var(--vcc-text)); }
      .vcc-header [data-action="pv_charge"] { color: color-mix(in srgb, var(--vcc-pv-charge) 48%, var(--vcc-text)); }
      .vcc-header :is([data-action="discharge"], [data-feed-in="reduced"]) {
        color: color-mix(in srgb, var(--vcc-warning) 54%, var(--vcc-text));
      }
      #status-details {
        order: 2; flex: 1 0 100%; margin: 0; border-top: 1px solid var(--vcc-border);
        padding-top: 6px; font-size: 14px; line-height: 1.4;
      }
      #status-details div { display: flex; justify-content: space-between; gap: 8px; padding: 4px 0; }
      #status-details dt { color: var(--vcc-text2); }
      #status-details dd { margin: 0; font-weight: 500; text-align: right; }

      .gx-connection { --mdc-icon-size: 20px; color: var(--vcc-text2); }
      .gx-connection[data-connected="true"] { color: var(--vcc-success); }
      .gx-connection[data-connected="false"] { color: var(--vcc-error); }

      .header-help {
        flex: 0 0 auto; gap: 4px; margin-left: auto;
        display: flex; align-items: center;
      }
      .help-btn {
        background: none; border: 0; padding: 4px; cursor: pointer;
        color: var(--vcc-text2); border-radius: 50%;
        display: flex; align-items: center; justify-content: center;
      }
      .help-btn:hover { color: var(--vcc-accent); background: rgba(0,0,0,0.06); }
      .help-btn ha-icon { --mdc-icon-size: 20px; }

      @container vcc-summary (max-width: 305px) {
        .header-summary strong { font-size: 12px; gap: 3px; }
        .header-summary ha-icon { --mdc-icon-size: 14px; }
      }
      @container vcc-summary (max-width: 148px) {
        .header-summary .feed-word { display: none; }
      }
      @container vcc-summary (max-width: 118px) {
        .header-summary ha-icon { display: none; }
      }
      /* Leave room for both message icons and a long recovery target. */
      @container (max-width: calc(274px + 6em)) {
        .vcc-header:has(.message-button) .header-title[aria-expanded="false"] + .header-summary {
          order: 1; flex-basis: 100%; min-height: 18px; margin-block: -4px;
        }
      }
      @container (max-width: 335px) {
        .header-title { font-size: .9375em; gap: 2px; }
      }
      @container (max-width: 310px) {
        .vcc-header[data-view="diagnostics"] .header-title ha-icon:first-child { display: none; }
      }
      @container vcc-header (max-width: 280px) {
        .header-title ha-icon:first-child,
        .header-summary:has(strong + strong) :is(ha-icon, .feed-word) { display: none; }
        .header-title[aria-expanded="false"] + .header-summary {
          order: 1; flex-basis: 100%; min-height: 18px; margin-block: -4px;
        }
      }

      /* ── Controller messages ──────────────────── */
      .message-status { display: flex; }
      .message-status:empty { position: absolute; }
      .message-button {
        display: inline-flex; align-items: center; justify-content: center; gap: 3px;
        min-width: 32px; min-height: 32px; padding: 4px; border: 0; border-radius: 16px;
        background: none; cursor: pointer;
      }
      .message-button:hover { background: color-mix(in srgb, var(--vcc-text) 6%, transparent); }
      .warning-icon { --mdc-icon-size: 21px; color: #f5bc00; }
      .error-icon {
        --mdc-icon-size: 20px; color: var(--vcc-error); border-radius: 50%;
        background: color-mix(in srgb, currentColor 14%, transparent);
      }
      @media (prefers-reduced-motion: no-preference) {
        .message-button:not(:hover, :focus-visible) ha-icon {
          animation: vcc-pulse 2.6s ease-in-out infinite;
        }
      }
      @keyframes vcc-pulse { 50% { opacity: .58; } }
      .message-dialog {
        width: min(420px, calc(100% - 32px)); max-width: none;
        padding: 0; border: 0; border-radius: 14px; background: var(--vcc-bg);
        box-shadow: 0 12px 48px rgba(0,0,0,.25);
      }
      .message-dialog::backdrop { background: rgba(0,0,0,.4); }
      .message-dialog .vcc-help-dialog {
        width: 100%; padding: 0; gap: 0; overflow: hidden; box-shadow: none; animation: none;
      }
      .message-dialog .vcc-help-header {
        flex: none; padding: 14px 16px; border-bottom: 1px solid var(--vcc-border);
      }
      .message-dialog h2 { font-size: 16px; line-height: 1.4; margin: 0; }
      .control-blocked { font-size: 13px; color: var(--vcc-text2); }
      .message-body {
        display: flex; flex-direction: column; gap: 16px; padding: 16px; overflow: auto;
        overscroll-behavior: contain; overflow-wrap: anywhere; font-size: 14px; line-height: 1.4;
      }
      .message-group h3 {
        display: flex; align-items: center; gap: 8px; margin: 0 0 8px; font-size: inherit;
      }
      .message-group h3 span {
        font-size: 12px; color: var(--vcc-text2); margin-left: auto;
      }
      .message-group ul {
        margin: 0; padding: 0 12px; border-radius: 10px; list-style: none;
        background: color-mix(in srgb, var(--vcc-text) 4%, var(--vcc-bg));
      }
      .message-group li { padding: 10px 0; }
      .message-group li + li { border-top: 1px solid var(--vcc-border); }
      .message-group li strong { display: block; font-size: 13px; font-weight: 600; }
      .message-group li span { color: var(--vcc-text2); }
      .message-body a { color: var(--vcc-accent); font-weight: 500; }
      .message-body p { margin: 0; }

      /* ── Help dialog ─────────────────────────── */
      .vcc-help-overlay {
        position: fixed; inset: 0;
        background: rgba(0,0,0,0.35);
        display: flex; align-items: center; justify-content: center;
        z-index: 9999;
        animation: vcc-help-fade .15s ease-out;
      }
      .vcc-help-dialog {
        box-sizing: border-box;
        background: var(--vcc-bg);
        color: var(--vcc-text);
        border-radius: 10px;
        width: min(420px, calc(100vw - 32px));
        max-height: 80vh;
        overflow: auto;
        padding: 16px;
        display: flex; flex-direction: column; gap: 12px;
        box-shadow: 0 10px 40px rgba(0,0,0,0.3);
        animation: vcc-help-pop .15s ease-out;
      }
      .vcc-help-header {
        display: flex; align-items: center; justify-content: space-between;
        gap: 8px;
      }
      .vcc-help-title { font-weight: 600; font-size: 0.95em; }
      .vcc-help-close {
        background: none; border: 0; cursor: pointer;
        color: var(--vcc-text2); padding: 4px; border-radius: 50%;
        display: flex; align-items: center; justify-content: center;
      }
      .vcc-help-close:hover { background: rgba(0,0,0,0.08); color: var(--vcc-text); }
      .vcc-help-close ha-icon { --mdc-icon-size: 20px; }
      .vcc-help-body {
        font-size: 0.88em; line-height: 1.45;
        color: var(--vcc-text);
        display: flex; flex-direction: column; gap: 12px;
      }
      .vcc-help-section code { overflow-wrap: anywhere; }
      .vcc-help-section { display: flex; flex-direction: column; gap: 6px; }
      .vcc-help-heading {
        margin: 0;
        font-size: 0.78em; font-weight: 600;
        color: var(--vcc-accent);
        text-transform: uppercase; letter-spacing: 0.5px;
        border-bottom: 1px solid var(--vcc-border);
        padding-bottom: 4px;
      }
      .vcc-help-list {
        margin: 0; padding-left: 18px;
        display: flex; flex-direction: column; gap: 4px;
      }
      .vcc-help-list li { font-size: 0.92em; }
      .vcc-help-list li::marker { color: var(--vcc-text2); }
      .vcc-help-limits { display: flex; flex-wrap: wrap; gap: 12px 24px; margin: 0; }
      .vcc-help-limits dt { color: var(--vcc-text2); font-size: 0.85em; }
      .vcc-help-limits dd { margin: 2px 0 0; font-weight: 600; }
      .setting-help-label, .setting-help-icon {
        background: none; border: 0; cursor: pointer; font-family: inherit;
        color: var(--vcc-help-color, #039be5);
      }
      .setting-help-label {
        padding: 2px 0; text-align: left; border-radius: 2px;
        text-decoration: underline dashed var(--vcc-help-color, #039be5);
        text-underline-offset: 3px;
      }
      .setting-help-icon {
        display: inline-flex; align-items: center; justify-content: center;
        flex: 0 0 auto; padding: 4px; border-radius: 50%;
      }
      .setting-help-icon ha-icon { --mdc-icon-size: 20px; }
      .setting-help-icon:hover { background: rgba(3,155,229,0.12); }
      .setting-help-label:focus-visible, .setting-help-icon:focus-visible,
      .vcc-help-close:focus-visible, .help-btn:focus-visible, .message-button:focus-visible, .header-title:focus-visible {
        outline: 2px solid var(--vcc-help-color, #039be5); outline-offset: 3px;
      }
      @keyframes vcc-help-fade { from { opacity: 0; } to { opacity: 1; } }
      @keyframes vcc-help-pop  { from { transform: scale(0.96); opacity: 0; } to { transform: scale(1); opacity: 1; } }

      /* ── Content ───────────────────────────────── */
      .card-content { container-type: inline-size; padding: 12px 16px 16px; }

      .gx-targets { overflow-x: auto; margin: 6px 0; }
      .gx-targets table { width: 100%; border-collapse: collapse; font-size: 0.8em; }
      .gx-targets th, .gx-targets td {
        padding: 5px 3px; border-bottom: 1px solid var(--vcc-border);
        text-align: right; font-variant-numeric: tabular-nums;
      }
      .gx-targets th:first-child { text-align: left; }
      .gx-targets span { display: block; font-weight: normal; color: var(--secondary-text-color); }
      .gx-readings { margin: 4px 0; font-size: 0.9em; }
      .gx-readings div { display: flex; justify-content: space-between; gap: 8px; padding: 3px 0; }
      .gx-readings dd { margin: 0; font-variant-numeric: tabular-nums; text-align: right; }

      /* ── Warning ───────────────────────────────── */
      .warning {
        display: flex; align-items: center; gap: 8px;
        padding: 16px; color: var(--vcc-warning); font-size: 0.9em;
      }
      .warning code {
        background: var(--vcc-border); padding: 2px 6px;
        border-radius: 4px; font-size: 0.9em;
      }

      /* ── Sections ──────────────────────────────── */
      .section { margin-bottom: 16px; }
      .section:last-of-type { margin-bottom: 8px; }
      .section-header {
        display: flex; align-items: center; gap: 6px;
        padding: 6px 0; font-size: 0.8em; font-weight: 600;
        color: var(--vcc-accent); text-transform: uppercase;
        letter-spacing: 0.5px;
        border-bottom: 1px solid var(--vcc-border); margin-bottom: 8px;
      }
      .section-header ha-icon { --mdc-icon-size: 16px; }
      .section-title.setting-help-label {
        font: inherit; letter-spacing: inherit; text-transform: inherit; color: inherit;
      }
      .section-content { display: flex; flex-direction: column; gap: 0px; }

      .fold { border-top: 1px solid var(--vcc-border); }
      .fold > summary, .record-heading {
        display: flex; align-items: center; gap: 8px; font-size: 14px; font-weight: 500;
        color: var(--vcc-text); line-height: 1.35;
      }
      .fold > summary { cursor: pointer; min-height: 44px; list-style: none; }
      .fold > summary::-webkit-details-marker { display: none; }
      .fold > summary::after {
        content: ''; width: 7px; height: 7px; flex: none; margin: 0 5px 4px auto;
        border: solid var(--vcc-text2); border-width: 0 1.5px 1.5px 0; transform: rotate(45deg);
      }
      .fold[open] > summary::after { transform: rotate(225deg); margin-block: 4px 0; }
      .fold > summary ha-icon, .record-heading ha-icon {
        flex: none; --mdc-icon-size: 18px; color: var(--vcc-accent);
      }
      .fold > summary span { white-space: nowrap; }
      .fold > summary span, .record-heading span {
        margin-left: auto; font-size: 12px; font-weight: 400; color: var(--vcc-text2); text-align: right;
      }
      .recording .fold > summary::after { margin-left: 6px; }

      /* ── Diagnostics ──────────────────────────── */
      .recording {
        font-size: 0.9em; color: var(--vcc-text); line-height: 1.5;
        overflow-wrap: anywhere; font-variant-numeric: tabular-nums;
      }
      .record-panel {
        background: color-mix(in srgb, var(--vcc-accent) 5%, var(--vcc-bg));
        border-radius: 12px; padding: 12px; margin-bottom: 12px;
      }
      .record-heading { font-weight: 600; margin-bottom: 12px; }
      .record-heading span { flex: none; }
      .record-heading .record-live { color: var(--vcc-error); }
      .record-panel progress { display: block; width: 100%; height: 6px; accent-color: var(--vcc-accent); }
      .record-panel p { margin: 4px 0; color: var(--vcc-text2); font-size: 0.9em; }
      .recording label, .record-title, .record-pages, .record-presets {
        display: flex; flex-wrap: wrap; gap: 8px; align-items: center;
        justify-content: space-between; margin: 8px 0;
      }
      .recording input, .recording button, .recording select {
        box-sizing: border-box; min-height: 44px; min-width: 0; max-width: 100%; padding: 6px 10px;
        border: 1px solid var(--vcc-border); border-radius: 8px;
        background: var(--vcc-bg); color: inherit; font: inherit;
      }
      .recording input { width: 7em; }
      .recording input[type=checkbox] { width: 24px; }
      .recording textarea { width: 100%; min-height: 12em; box-sizing: border-box; }
      .recording input[type=text] { flex: 1 1 12em; }
      .record-note { white-space: pre-wrap; overflow-wrap: anywhere; }
      .recording button { font-weight: 500; cursor: pointer; }
      .recording button:hover { border-color: var(--vcc-accent); }
      .recording button:disabled { opacity: 0.5; cursor: default; }
      .recording button[aria-pressed=true], .recording .record-action {
        color: var(--text-primary-color, white); background: var(--vcc-accent); border-color: var(--vcc-accent);
      }
      .recording .record-action { width: 100%; margin: 8px 0 16px; }
      .record-panel :is(input, select) { min-height: 36px; }
      .record-panel label { flex-wrap: nowrap; }
      .record-panel label :is(input, select) { flex-shrink: 0; max-width: 60%; }
      .record-panel input[type=text] { flex: 1 1 8em; }
      @container (max-width: 260px) {
        .record-panel label { flex-wrap: wrap; }
        .record-panel label :is(input, select) { width: 100%; max-width: 100%; }
        .record-panel .record-presets { display: grid; grid-template-columns: repeat(2, 1fr); }
      }
      .record-panel .record-stats {
        grid-template-columns: repeat(auto-fit, minmax(min(100%, 10em), 1fr));
      }
      .record-panel .record-action {
        display: flex; align-items: center; justify-content: center; gap: 6px; --mdc-icon-size: 18px;
        margin: 12px 0 0; min-height: 40px;
      }
      .record-panel .record-marker {
        background: var(--vcc-bg); color: var(--vcc-text); border-color: var(--vcc-border);
      }
      .record-presets { gap: 4px; }
      .record-presets button { flex: 1 0 auto; padding: 4px; min-height: 34px; }
      .record-presets button[aria-pressed=true] {
        color: var(--vcc-text); background: color-mix(in srgb, var(--vcc-accent) 15%, var(--vcc-bg));
      }
      .record-pages button { min-width: 44px; font-size: 1.3em; }
      .record-pages { display: grid; grid-template-columns: auto 1fr auto; gap: 4px; }
      .record-pages label { flex-wrap: nowrap; gap: 4px; justify-content: center; min-width: 0; }
      .record-pages input { width: 5.2em; padding: 2px; }
      .recording .section-header { justify-content: space-between; flex-wrap: wrap; }
      .recording .section-header span { text-transform: none; letter-spacing: normal; color: var(--vcc-text2); }
      .recording article { border-bottom: 1px solid var(--vcc-border); padding-bottom: 10px; }
      .record-title strong { flex: 1 1 12em; }
      .record-stats {
        display: grid; gap: 6px 16px; margin: 8px 0;
        grid-template-columns: repeat(auto-fit, minmax(min(100%, 12em), 1fr));
      }
      .record-stats div { display: flex; flex-wrap: wrap; gap: 4px; justify-content: space-between; }
      .recording details:not(.fold) { border-top: 1px solid var(--vcc-border); padding: 2px 0; }
      .recording details:not(.fold) > summary { display: flex; padding: 10px 0; gap: 6px; cursor: pointer; }
      .recording details:not(.fold) > summary::before { content: '▸'; }
      .recording details:not(.fold)[open] > summary::before { content: '▾'; }
      .recording summary strong { margin-left: auto; text-align: right; }
      .recording [role=alert] { color: var(--vcc-error); }
      .plot-key, .plot-axis {
        display: flex; flex-wrap: wrap; align-items: baseline; gap: 2px 12px;
        margin: 8px 0 4px; font-size: .9em;
      }
      .plot-area .plot-key, .plot-axis { position: relative; z-index: 1; background: var(--vcc-bg); }
      .plot-key i {
        display: inline-block; width: .75em; height: .75em; margin-right: 4px; border-radius: 2px;
      }
      .plot-findings {
        display: grid; gap: 6px; max-height: 16em; overflow-y: auto; margin-bottom: 12px;
      }
      .plot-findings button { text-align: left; }
      .plot-findings button[aria-current=true] { border-color: var(--vcc-accent); }
      [data-severity="critical"] { border-left: 4px solid var(--vcc-error); padding-left: 6px; }
      [data-severity="warning"] { border-left: 4px solid var(--vcc-warning); padding-left: 6px; }
      [data-severity="observation"] { border-left: 4px solid var(--vcc-info); padding-left: 6px; }
      .plot-area { position: relative; cursor: crosshair; user-select: none; overflow: hidden; }
      .plot { display: block; width: 100%; height: 64px; background: var(--secondary-background-color, #8080800d); }
      .plot.bands { height: 10px; }
      .plot.markers { height: 50px; }
      .plot.markers rect { cursor: pointer; }
      .plot-cursor, .plot-gap { position: absolute; inset-block: 0; pointer-events: none; }
      .plot-cursor {
        width: 2px; margin-left: -1px; background: var(--vcc-text); box-shadow: 0 0 0 1px var(--vcc-bg); opacity: .7;
      }
      .plot-gap { background: currentColor; opacity: .12; min-width: 1px; }
      .plot-axis { justify-content: space-between; }
      .recording .plot-slider { width: 100%; margin: 0; padding: 0; accent-color: var(--vcc-accent); }

      /* ── Control rows ──────────────────────────── */
      .control-row {
        display: flex; align-items: center;
        justify-content: space-between;
        min-height: 36px; gap: 12px;
      }
      .control-row.slider-row {
        flex-direction: column;
        align-items: stretch;
        gap: 2px;
        min-height: auto;
      }
      .control-label {
        font-size: 0.88em; color: var(--vcc-text); flex-shrink: 0;
        width: 180px;
      }
      .control-label.setting-help-label, .blocked-label.setting-help-label {
        color: var(--vcc-text);
      }
      .control-row.slider-row > .control-label {
        width: auto;
      }
      .control-row.toggle-row > .control-label {
        flex: 1; width: auto; text-align: right;
      }
      .control-row.toggle-pair {
        gap: 16px;
      }
      .overview-toggle-row {
        display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 16px;
      }
      .toggle-pair-item {
        display: flex; align-items: center; gap: 8px;
        flex: 1 1 0; min-width: 0;
      }
      .toggle-pair-item > .control-label {
        flex: 1; width: auto; text-align: right;
      }
      @container (max-width: 325px) {
        .control-row.toggle-pair { flex-direction: column; align-items: stretch; gap: 0; }
        .overview-toggle-row { grid-template-columns: 1fr; gap: 0; }
        .toggle-pair-item, .control-row.toggle-row { flex: auto; min-height: 40px; }
        .toggle-pair-item > .control-label,
        .control-row.toggle-row:not(.relative-mode-toggle) > .control-label { text-align: left; }
      }
      .auto-mode-toggles {
        display: flex; flex-wrap: wrap; align-items: flex-start; gap: 0 16px;
      }
      .auto-mode-toggles > div { flex: 1 1 auto; }
      .relative-mode-toggle { justify-content: flex-end; gap: 8px; }
      .control-row.relative-mode-toggle > .control-label { flex: 0; }

      /* ── Mode selector ─────────────────────────── */
      .gx-recovery {
        display: flex; gap: 8px; align-items: center; flex-wrap: wrap;
        margin-bottom: 12px; font-size: 0.9em; color: var(--vcc-text2);
      }
      .gx-recovery .mode-btn { font-size: inherit; color: var(--vcc-accent); }
      .mode-group {
        container-type: inline-size;
        display: flex; gap: 4px; flex-wrap: wrap; margin-bottom: 8px;
      }
      .mode-btn {
        display: flex; align-items: center; gap: 4px;
        padding: 6px 10px; border: 1px solid var(--vcc-border);
        border-radius: 8px; background: none; color: var(--vcc-text2);
        cursor: pointer; font-size: 0.78em; font-family: inherit;
        transition: all 0.15s ease;
      }
      .mode-btn ha-icon { --mdc-icon-size: 16px; flex: none; }
      .mode-btn:hover:not(:disabled) { border-color: var(--vcc-accent); color: var(--vcc-accent); }
      .mode-btn:disabled { cursor: not-allowed; opacity: 0.5; }

      .mode-btn[data-mode="off"].active            { background: rgba(158,158,158,0.12); border-color: var(--vcc-disabled); color: var(--vcc-disabled); font-weight: 600; }
      .mode-btn[data-mode="auto"].active            { background: rgba(33,150,243,0.12);  border-color: var(--vcc-info);     color: var(--vcc-info);     font-weight: 600; }
      .mode-btn[data-mode="manual"].active          { background: rgba(255,152,0,0.12);   border-color: var(--vcc-warning);  color: var(--vcc-warning);  font-weight: 600; }
      .mode-btn[data-mode="force_charge"].active    { background: rgba(76,175,80,0.12);   border-color: var(--vcc-success);  color: var(--vcc-success);  font-weight: 600; }
      .mode-btn[data-mode="force_discharge"].active { background: rgba(244,67,54,0.12);   border-color: var(--vcc-error);    color: var(--vcc-error);    font-weight: 600; }

      @container (max-width: 490px) {
        .mode-group .mode-btn { flex: 1 0 29%; justify-content: center; padding: 6px 4px; }
        .mode-group .mode-btn[data-mode^="force_"] { flex-basis: 45%; }
      }

      /* ── Status row ────────────────────────────── */
      .status-row { display: flex; gap: 16px; flex-wrap: wrap; }
      .status-item {
        display: flex; align-items: center; gap: 4px;
        font-size: 0.88em; color: var(--vcc-text2);
      }
      .status-item ha-icon { --mdc-icon-size: 16px; }
      .toggle-tooltip { display: inline-flex; }
      .toggle-tooltip[title] ha-switch { pointer-events: none; }

      .setpoint-result, .calculation-terms { font-variant-numeric: tabular-nums; }
      .setpoint-result strong { font-weight: 600; }
      .setpoint-header .setpoint-result {
        margin-inline-start: auto; font-size: 1.25em; letter-spacing: normal; white-space: nowrap;
      }
      @container (max-width: 17em) {
        .setpoint-header { font-size: min(0.8em, 5.8cqi); letter-spacing: normal; }
        .setpoint-header ha-icon { display: none !important; }
        .setpoint-header .setpoint-result { font-size: 1em; }
      }
      .setpoint-calculation .setpoint-result {
        padding-bottom: 10px; font-size: 1.15em; border-bottom: 1px solid var(--vcc-border);
      }
      .calculation-terms { display: grid; gap: 10px; margin: 10px 0 0; }
      .calculation-term {
        display: grid; grid-template-columns: minmax(0, 1fr) auto; column-gap: 12px;
        align-items: center; overflow-wrap: anywhere;
      }
      .calculation-term dd { margin: 0; }
      .calculation-term dd:first-of-type { grid-column: 2; grid-row: 1 / 3; font-weight: 600; }
      .calculation-detail { font-size: 0.85em; color: var(--vcc-text2); }
      :is(.setpoint-result, .calculation-term)[data-direction="idle"] { color: var(--vcc-text2); }
      :is(.setpoint-result, .calculation-term)[data-direction="charge"] { color: var(--vcc-success); }
      :is(.setpoint-result, .calculation-term)[data-direction="discharge"] { color: var(--vcc-error); }
      .calculation-term dt { color: var(--vcc-text); }
      .calculation-unavailable { padding-top: 10px; color: var(--vcc-text2); }

      /* ── Price formulas ──────────────────────────── */
      .price-formula-field {
        display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); align-items: center;
        gap: 8px; margin: 6px 0;
      }
      .price-formula-field small { grid-column: 1 / -1; color: var(--vcc-error); }
      .price-formula-field input[aria-invalid="true"] { border-color: var(--vcc-error); }
      .price-formula-field input {
        box-sizing: border-box; min-width: 0; width: 100%; min-height: 36px;
        padding: 4px 8px; font: inherit; color: var(--vcc-text);
        background: var(--vcc-bg); border: 1px solid var(--vcc-border); border-radius: 6px;
      }
      .price-formula-field input:focus-visible { outline: 2px solid var(--vcc-accent); }

      /* ── Slider ────────────────────────────────── */
      .slider-wrap {
        display: flex; align-items: center; gap: 8px;
        flex: 1; min-width: 0;
      }
      .slider-container {
        position: relative; flex: 1; min-width: 0;
        display: flex; align-items: center;
      }
      .slider-tooltip {
        position: absolute; bottom: 100%; margin-bottom: 6px;
        transform: translateX(-50%);
        background: var(--vcc-text, #212121); color: var(--vcc-bg, #fff);
        padding: 3px 8px; border-radius: 4px;
        font-size: 0.75em; font-weight: 600; white-space: nowrap;
        pointer-events: none; z-index: 1;
      }
      .slider-tooltip::after {
        content: ''; position: absolute;
        top: 100%; left: 50%; transform: translateX(-50%);
        border: 4px solid transparent;
        border-top-color: var(--vcc-text, #212121);
      }
      .slider-container input[type="range"] {
        flex: 1; min-width: 0; height: 4px; width: 100%;
        -webkit-appearance: none; appearance: none;
        background: var(--vcc-border); border-radius: 2px; outline: none;
        touch-action: none;
      }
      .slider-container input[type="range"]::-webkit-slider-thumb {
        -webkit-appearance: none; width: 16px; height: 16px;
        border-radius: 50%; background: var(--vcc-accent);
        cursor: pointer; border: 2px solid var(--vcc-bg);
        box-shadow: 0 1px 3px rgba(0,0,0,0.2);
        opacity: 0.5; transition: opacity 0.2s, transform 0.2s;
      }
      .slider-container input[type="range"].unlocked::-webkit-slider-thumb {
        opacity: 1; transform: scale(1.3);
      }
      .slider-container input[type="range"]::-moz-range-thumb {
        width: 12px; height: 12px; border-radius: 50%;
        background: var(--vcc-accent); cursor: pointer;
        border: 2px solid var(--vcc-bg);
        box-shadow: 0 1px 3px rgba(0,0,0,0.2);
        opacity: 0.5; transition: opacity 0.2s, transform 0.2s;
      }
      .slider-container input[type="range"].unlocked::-moz-range-thumb {
        opacity: 1; transform: scale(1.3);
      }
      .slider-container input[type="range"]:disabled {
        background: var(--vcc-disabled); cursor: not-allowed;
      }
      .slider-container input[type="range"]:disabled::-webkit-slider-thumb {
        background: var(--vcc-disabled); cursor: not-allowed;
      }
      .slider-container input[type="range"]:disabled::-moz-range-thumb {
        background: var(--vcc-disabled); cursor: not-allowed;
      }
      .slider-hold-progress {
        position: absolute; bottom: -3px; left: 0; right: 0;
        height: 2px; border-radius: 1px; overflow: hidden;
        pointer-events: none;
      }
      .slider-hold-progress::after {
        content: ''; display: block; height: 100%;
        background: var(--vcc-accent); width: 0%;
        border-radius: 1px;
      }
      .slider-hold-progress.active::after {
        width: 100%; transition: width 1s linear;
      }
      .slider-hold-progress.done::after {
        width: 100%; background: var(--vcc-accent);
      }
      .slider-container input:focus-visible { outline: 2px solid var(--vcc-accent); outline-offset: 6px; }
      .slider-row small { color: var(--vcc-text2); }
      .slider-value {
        font-size: 0.82em; font-weight: 500; color: var(--vcc-text);
        min-width: 70px; text-align: right; white-space: nowrap;
      }

      /* ── Hour chips ────────────────────────────── */
      .blocked-group { margin-bottom: 10px; }
      .blocked-group:last-child { margin-bottom: 0; }
      .blocked-label {
        display: block; font-size: 0.82em;
        color: var(--vcc-text2); margin-bottom: 6px;
      }
      .hour-grid {
        display: grid; grid-template-columns: repeat(12, 1fr); gap: 3px;
      }
      .hour-chip {
        display: flex; align-items: center; justify-content: center;
        padding: 4px 0; border: 1px solid var(--vcc-border);
        border-radius: 4px; background: none; color: var(--vcc-text2);
        cursor: pointer; font-size: 0.72em; font-family: inherit;
        transition: all 0.15s ease;
      }
      .hour-chip:hover:not(:disabled) { border-color: var(--vcc-accent); color: var(--vcc-accent); }
      .hour-chip.blocked {
        background: rgba(244,67,54,0.12); border-color: var(--vcc-error);
        color: var(--vcc-error); font-weight: 600;
      }
      .hour-chip.replan {
        background: rgba(33,150,243,0.12); border-color: var(--vcc-info);
        color: var(--vcc-info); font-weight: 600;
      }
      .hour-chip.charge {
        background: rgba(76,175,80,0.12); border-color: var(--vcc-success);
        color: var(--vcc-success); font-weight: 600;
      }
      .hour-chip.pv {
        background: rgba(255,183,77,0.15); border-color: var(--vcc-pv-charge);
        color: var(--vcc-pv-charge); font-weight: 600;
      }
      .hour-chip.discharge {
        background: rgba(255,102,0,0.12); border-color: var(--vcc-warning);
        color: var(--vcc-warning); font-weight: 600;
      }
      .hour-chip:disabled { opacity: .5; cursor: default; }
      @container (max-width: 320px) {
        .hour-grid { grid-template-columns: repeat(8, 1fr); }
      }

      /* ── Plan page tabs ────────────────────────── */
      .plan-container {
        display: flex; flex-direction: column; gap: 12px;
      }
      .plan-page-tabs {
        display: flex; gap: 4px; flex-wrap: wrap; align-items: stretch;
      }
      .plan-page-btn {
        display: flex; align-items: center; gap: 1px;
        padding: 4px 6px; border: 1px solid var(--vcc-border);
        border-radius: 8px; background: none; color: var(--vcc-text2);
        cursor: pointer; font-size: 0.78em; font-family: inherit;
        transition: all 0.15s ease;
      }
      .plan-page-btn:hover { border-color: var(--vcc-accent); color: var(--vcc-accent); }
      .plan-page-btn.active {
        background: rgba(33,150,243,0.12);
        border-color: var(--vcc-info);
        color: var(--vcc-info);
        font-weight: 600;
      }
      .plan-page-btn ha-icon { --mdc-icon-size: 14px; }
      .plan-tab-select {
        background: none; border: none; padding: 2px 4px;
        cursor: pointer; font: inherit; font-weight: 600; color: inherit;
        display: flex; align-items: center;
        max-width: 90px; overflow: hidden;
        text-overflow: ellipsis; white-space: nowrap;
      }
      .plan-tab-check {
        display: flex; align-items: center;
        color: inherit; opacity: 0.55;
      }
      .plan-tab-check.checked { opacity: 1; color: var(--vcc-success); }
      .plan-tab-add { font-weight: 700; }

      /* ── Fixed plan editor ─────────────────────── */
      .fixed-plan-editor {
        display: flex; flex-direction: column; gap: 10px;
      }
      .fixed-plan-header {
        display: flex; align-items: center; justify-content: space-between;
      }
      .fixed-plan-title-row {
        display: flex; align-items: center; gap: 4px;
        min-width: 0;
      }
      .fixed-plan-title {
        font-size: 0.95em; font-weight: 600; color: var(--vcc-text);
        overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
      }
      .plan-name-pen,
      .plan-name-confirm,
      .plan-name-cancel {
        display: flex; align-items: center;
        padding: 2px; border: none; background: none;
        color: var(--vcc-text2); cursor: pointer;
      }
      .plan-name-pen:hover { color: var(--vcc-accent); }
      .plan-name-confirm:hover { color: var(--vcc-success); }
      .plan-name-cancel:hover { color: var(--vcc-error); }
      .plan-name-pen ha-icon,
      .plan-name-confirm ha-icon,
      .plan-name-cancel ha-icon { --mdc-icon-size: 16px; }
      .plan-name-input {
        font: inherit; font-size: 0.95em; font-weight: 600;
        color: var(--vcc-text); background: none;
        border: 1px solid var(--vcc-border); border-radius: 6px;
        padding: 4px 8px; width: 130px; min-width: 0;
      }
      .plan-name-input:focus {
        outline: none; border-color: var(--vcc-accent);
      }
      .fixed-plan-actions {
        display: flex; gap: 6px; align-items: center;
      }
      .fixed-plan-activate {
        display: flex; align-items: center; gap: 4px;
        padding: 5px 10px; border: 1px solid var(--vcc-border);
        border-radius: 8px; background: none; color: var(--vcc-text2);
        cursor: pointer; font-size: 0.78em; font-family: inherit;
        transition: all 0.15s ease;
      }
      .fixed-plan-activate ha-icon { --mdc-icon-size: 16px; }
      .fixed-plan-activate:hover { border-color: var(--vcc-success); color: var(--vcc-success); }
      .fixed-plan-activate.checked {
        background: rgba(76,175,80,0.12); border-color: var(--vcc-success);
        color: var(--vcc-success); font-weight: 600;
      }
      .fixed-plan-remove {
        display: flex; align-items: center;
        padding: 5px 8px; border: 1px solid var(--vcc-border);
        border-radius: 8px; background: none; color: var(--vcc-text2);
        cursor: pointer; font-family: inherit;
        transition: all 0.15s ease;
      }
      .fixed-plan-remove ha-icon { --mdc-icon-size: 16px; }
      .fixed-plan-remove:hover { border-color: var(--vcc-error); color: var(--vcc-error); }
      .fixed-plan-hint {
        font-size: 0.75em; color: var(--vcc-text2);
      }

      /* ── Action buttons ────────────────────────── */
      .actions {
        display: flex; gap: 8px; padding-top: 8px; flex-wrap: wrap;
      }
      .action-btn {
        display: flex; align-items: center; gap: 6px;
        padding: 8px 14px; border: 1px solid var(--vcc-border);
        border-radius: 8px; background: none; color: var(--vcc-text);
        cursor: pointer; font-size: 0.82em; font-family: inherit;
        transition: all 0.15s ease;
      }
      .action-btn:hover { background: rgba(0,0,0,0.04); }
      .action-btn.primary {
        background: var(--vcc-accent); border-color: var(--vcc-accent); color: #fff;
      }
      .action-btn.primary:hover { opacity: 0.9; }
      .action-btn ha-icon { --mdc-icon-size: 16px; }

      /* ── Plan chart ────────────────────────────── */
      .plan-chart-container {
        display: flex; flex-direction: column; gap: 12px;
      }
      .plan-chart {
        display: block; width: 100%; height: auto; min-width: 0;
        font-family: inherit;
      }
      .plan-price-plots { display: flex; flex-direction: column; gap: 6px; }
      .plan-price-plot-title { font-size: 0.8em; font-weight: 600; color: var(--vcc-text2); }
      .plan-axis-label {
        font-size: 16px;
        fill: var(--vcc-text2, #757575);
      }
      .plan-axis-unit {
        font-size: 15px;
        fill: var(--vcc-text2, #757575);
      }
      .plan-threshold-label {
        font-size: 11px;
        font-weight: 700;
      }
      .threshold-line-group {
        cursor: grab; touch-action: none;
        -webkit-user-select: none; user-select: none;
      }
      .threshold-hit-area,
      .threshold-visible-line,
      .plan-threshold-label {
        touch-action: none;
        -webkit-user-select: none; user-select: none;
      }
      .threshold-hit-area {
        pointer-events: stroke;
      }
      .threshold-line-group .threshold-visible-line {
        transition: stroke-width 0.2s;
      }
      .threshold-line-group.threshold-holding .threshold-visible-line {
        stroke-width: 2.5;
        animation: threshold-pulse 1s linear;
      }
      .threshold-line-group.threshold-unlocked .threshold-visible-line {
        stroke-width: 3;
      }
      .threshold-line-group.threshold-unlocked {
        cursor: ns-resize;
      }
      :host(.threshold-drag-active) .plan-chart-container {
        touch-action: none;
      }
      @keyframes threshold-pulse {
        0% { stroke-opacity: 0.5; }
        100% { stroke-opacity: 1; }
      }
      .plan-current-hour {
        font-weight: 700;
        fill: var(--vcc-accent, #03a9f4);
      }
      .plan-bar-group {
        cursor: pointer;
      }
      .plan-bar-group[data-past="true"] {
        cursor: default;
      }
      .plan-bar-group:focus-visible, .plan-picker-btn:focus-visible {
        outline: 2px solid var(--vcc-accent, #03a9f4);
        outline-offset: 2px;
      }
      .plan-bar-hit {
        pointer-events: all;
      }
      .plan-pv-column {
        pointer-events: none;
      }
      .plan-hour-tooltip { pointer-events: none; }
      .plan-hour-details {
        box-sizing: border-box; width: max-content; max-width: 100%; padding: 5px 8px;
        background: var(--vcc-bg, #fff); color: var(--vcc-text, #212121);
        border: 1px solid var(--vcc-border, #ddd); border-radius: 5px;
        font-size: 12px; line-height: 1.25; font-variant-numeric: tabular-nums;
        display: flex; flex-direction: column; gap: 2px;
      }
      .plan-price-details { padding: 4px 6px; font-size: 14px; line-height: 1.12; }
      .plan-price-details table { border-collapse: collapse; font: inherit; white-space: nowrap; }
      .plan-price-details :is(th, td) { padding: 0 7px 0 0; text-align: right; }
      .plan-price-details :is(th, td):last-child { padding: 0; text-align: left; }
      .vcc-help-dialog.plan-picker { width: min(340px, calc(100vw - 24px)); padding: 8px; gap: 4px; }
      .plan-picker [role="status"] { margin: 0; font-size: .78em; line-height: 1.3; color: var(--vcc-text2); }
      .plan-picker-periods, .plan-picker-actions { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 4px; }
      .plan-picker-actions { grid-template-columns: repeat(4, minmax(0, 1fr)); }
      .plan-picker button { min-height: 44px; font: inherit; font-size: .85em; cursor: pointer; }
      .plan-picker .vcc-help-close { min-width: 44px; flex-shrink: 0; }
      .plan-picker-period, .plan-picker-btn {
        border: 1px solid var(--vcc-border); border-radius: 6px;
        background: var(--vcc-card-bg, var(--card-background-color, #fff)); color: var(--vcc-text); padding: 4px;
      }
      .plan-picker-period { display: flex; flex-direction: column; justify-content: center; gap: 2px; text-align: left; }
      .plan-picker-period span { font-size: .85em; line-height: 1.3; }
      @media (max-width: 359px) { .plan-picker-actions { grid-template-columns: repeat(2, minmax(0, 1fr)); } }
      .plan-picker-period[aria-pressed="true"] { border-color: var(--vcc-accent); box-shadow: inset 0 0 0 1px var(--vcc-accent); background: var(--vcc-accent-light, rgba(3,169,244,.12)); }
      .plan-picker button:disabled { opacity: .5; cursor: default; }
      .plan-picker button:focus-visible { outline: 2px solid var(--vcc-accent); outline-offset: 2px; }
      .plan-picker-btn[data-action="charge"] { border-color: var(--vcc-success); }
      .plan-picker-btn[data-action="pv_charge"] { border-color: var(--vcc-pv-charge); }
      .plan-picker-btn[data-action="discharge"] { border-color: var(--vcc-warning); }
      .plan-legend-dialog {
        padding: 0; border: 0; border-radius: 10px; background: transparent;
        max-width: none; box-shadow: 0 10px 40px rgba(0,0,0,.3);
      }
      .plan-legend-dialog::backdrop { background: rgba(0,0,0,.35); }
      .plan-legend-dialog .vcc-help-dialog { width: min(320px, calc(100vw - 32px)); box-shadow: none; }
      .plan-legend-dialog .plan-legend-item { gap: 10px; }
      .plan-legend-dialog .plan-legend-dot { box-sizing: border-box; width: 16px; height: 16px; }
      .plan-legend {
        display: flex; flex-wrap: wrap; gap: 12px;
        justify-content: center;
        font-size: 0.78em; color: var(--vcc-text2);
      }
      .plan-legend-item {
        display: flex; align-items: center; gap: 4px;
      }
      .plan-legend-dot {
        width: 10px; height: 10px; border-radius: 2px;
        flex-shrink: 0;
      }
      .plan-legend-dot-hatched {
        background:
          repeating-linear-gradient(
            135deg,
            transparent 0 5px,
            var(--legend-hatch, var(--vcc-bg, #fff)) 5px 7px,
            transparent 7px 10px
          ),
          var(--legend-base, var(--vcc-error, #f44336));
      }
      .plan-legend-dot-current {
        background: none;
        border: 1.5px dashed var(--vcc-accent, #03a9f4);
      }
      .plan-legend-line {
        width: 16px; height: 0;
        border-top: 2px dashed;
        flex-shrink: 0;
        align-self: center;
      }
      .plan-chart-label {
        display: grid; grid-template-columns: auto 1fr auto; align-items: center; gap: 4px 8px;
        font-size: 0.85em;
        font-weight: 600;
        color: var(--vcc-text, #212121);
        padding: 4px 0 0;
      }
      .plan-chart-label-muted {
        color: var(--vcc-text2, #757575);
        font-weight: 400;
        font-style: italic;
      }
      .plan-chart-date {
        font-weight: 400;
        color: var(--vcc-text2, #757575);
        font-size: 0.9em;
      }
      .plan-toolbar {
        display: flex; flex-wrap: wrap; gap: 6px 12px;
        align-items: center;
        justify-content: space-between;
        padding: 0 0 4px;
      }
      .plan-toolbar-right {
        display: flex; flex-wrap: wrap; flex: 1 1 auto;
        justify-content: flex-end;
        align-items: center;
        gap: 8px;
      }
      .plan-last-update {
        margin-right: auto;
        font-size: 0.75em;
        color: var(--vcc-text2, #757575);
      }
      .plan-current-price {
        display: flex;
        align-items: center;
        gap: 6px;
        font-size: 0.95em;
        color: var(--vcc-text, #212121);
      }
      .plan-current-price ha-icon {
        --mdc-icon-size: 18px;
        color: var(--vcc-text2, #757575);
      }
      .plan-recalc-btn {
        font-size: 0.78em;
        padding: 5px 10px;
      }
      .plan-legend-btn { grid-column: 3; grid-row: 1; font-size: 0.92em; padding: 5px 10px; }
      @container (max-width: 500px) {
        .plan-pv-totals { grid-column: 1 / -1; }
      }
      @container (max-width: 240px) {
        .plan-legend-btn ha-icon { display: none !important; }
      }
      .plan-recalc-btn:hover, .plan-legend-btn:hover {
        border-color: var(--vcc-accent, #03a9f4);
        color: var(--vcc-accent, #03a9f4);
      }
      .plan-controls {
        display: flex;
        align-items: center;
        gap: 0 12px;
        padding: 0 0 4px;
        flex-wrap: wrap;
      }
      .forecast-mode-row {
        display: flex;
        align-items: center;
        justify-content: center;
        flex-wrap: wrap;
        gap: 8px;
        font-size: 0.82em;
        border-top: 1px solid var(--vcc-border, #ddd);
        padding: 8px 0;
      }
      .forecast-mode-row .forecast-status { flex-basis: 100%; text-align: center; }
      .forecast-mode-row .forecast-status:empty { display: none; }
      .forecast-mode-row ha-icon { --mdc-icon-size: 20px; }
      .forecast-status { color: var(--vcc-text2, #757575); font-size: 0.85em; }
      .plan-control-toggle {
        display: flex;
        align-items: center;
        gap: 6px;
        font-size: 0.82em;
        color: var(--vcc-text, #212121);
        flex: 1 1 auto;
        min-height: 40px;
      }
      .plan-control-toggle ha-icon {
        --mdc-icon-size: 16px;
        color: var(--vcc-text2, #757575);
      }
      .plan-control-label {
        flex: 1;
        color: var(--vcc-text, #212121);
      }

      /* ── Cost chart ────────────────────────────── */
      .history-container {
        display: flex;
        flex-direction: column;
        gap: 12px;
      }
      .history-toolbar {
        display: flex;
        flex-direction: column;
        align-items: stretch;
        gap: 8px;
      }
      .cost-range-group {
        display: grid;
        grid-template-columns: repeat(4, minmax(0, 1fr));
        gap: 4px;
      }
      .cost-range-btn {
        display: flex;
        align-items: center;
        justify-content: center;
        gap: 4px;
        min-width: 0;
        padding: 7px 6px;
        border: 1px solid var(--vcc-border);
        border-radius: 8px;
        background: none;
        color: var(--vcc-text2);
        cursor: pointer;
        font-size: 0.78em;
        font-family: inherit;
        transition: all 0.15s ease;
      }
      .cost-range-btn ha-icon {
        --mdc-icon-size: 16px;
      }
      .cost-range-btn:hover {
        border-color: var(--vcc-accent);
        color: var(--vcc-accent);
      }
      .cost-range-btn.active {
        background: rgba(33,150,243,0.12);
        border-color: var(--vcc-info);
        color: var(--vcc-info);
        font-weight: 600;
      }
      .cost-range-btn span {
        min-width: 0;
        overflow: hidden;
        text-overflow: ellipsis;
        white-space: nowrap;
      }
      .cost-mode-group {
        display: flex;
        gap: 4px;
      }
      .cost-mode-btn {
        display: flex;
        align-items: center;
        justify-content: center;
        gap: 3px;
        padding: 7px 10px;
        border: 1px solid var(--vcc-border);
        border-radius: 8px;
        background: none;
        color: var(--vcc-text2);
        cursor: pointer;
        font-size: 0.78em;
        font-family: inherit;
        transition: all 0.15s ease;
      }
      .cost-mode-btn ha-icon {
        --mdc-icon-size: 16px;
      }
      .cost-mode-btn:hover {
        border-color: var(--vcc-accent);
        color: var(--vcc-accent);
      }
      .cost-mode-btn.active {
        background: rgba(33,150,243,0.12);
        border-color: var(--vcc-info);
        color: var(--vcc-info);
        font-weight: 600;
      }
      .cost-period-nav {
        display: grid;
        grid-template-columns: 34px minmax(0, 1fr) 34px 34px;
        align-items: center;
        gap: 6px;
      }
      .cost-period-btn,
      .cost-refresh-btn {
        display: flex;
        align-items: center;
        justify-content: center;
        width: 34px;
        height: 32px;
        border: 1px solid var(--vcc-border);
        border-radius: 8px;
        background: none;
        color: var(--vcc-text);
        cursor: pointer;
        font-family: inherit;
        transition: all 0.15s ease;
      }
      .cost-period-btn:hover:not(:disabled),
      .cost-refresh-btn:hover {
        border-color: var(--vcc-accent);
        color: var(--vcc-accent);
        background: rgba(0,0,0,0.04);
      }
      .cost-period-btn:disabled {
        opacity: 0.38;
        cursor: default;
        pointer-events: none;
      }
      .cost-period-btn ha-icon,
      .cost-refresh-btn ha-icon {
        --mdc-icon-size: 18px;
      }
      .cost-period-label {
        min-width: 0;
        text-align: center;
        color: var(--vcc-text);
        font-size: 0.88em;
        font-weight: 600;
        overflow: hidden;
        text-overflow: ellipsis;
        white-space: nowrap;
      }
      .cost-summary {
        display: grid;
        grid-template-columns: repeat(3, minmax(0, 1fr));
        gap: 6px;
      }
      .cost-summary-item {
        min-width: 0;
        padding: 8px 9px;
        border: 1px solid var(--vcc-border);
        border-radius: 8px;
      }
      .cost-summary-item span {
        display: block;
        color: var(--vcc-text2);
        font-size: 0.72em;
        margin-bottom: 2px;
      }
      .cost-summary-item strong {
        display: block;
        color: var(--vcc-text);
        font-size: 0.9em;
        white-space: nowrap;
        overflow: hidden;
        text-overflow: ellipsis;
      }
      .cost-summary-item.cost strong,
      .cost-summary-item.negative strong {
        color: var(--vcc-error);
      }
      .cost-summary-item.revenue strong,
      .cost-summary-item.positive strong {
        color: var(--vcc-success);
      }
      .cost-chart {
        width: 100%;
        height: auto;
        font-family: inherit;
      }
      .cost-axis-label {
        font-size: 16px;
        fill: var(--vcc-text2, #757575);
      }
      .cost-axis-unit {
        font-size: 16px;
        fill: var(--vcc-text2, #757575);
      }
      .cost-bar-group {
        cursor: pointer;
      }
      .cost-bar-tooltip .cost-tooltip-time {
        font-size: 16px;
        font-weight: 600;
        fill: var(--vcc-text, #212121);
      }
      .cost-bar-tooltip .cost-tooltip-cost {
        font-size: 16px;
        font-weight: 700;
        fill: var(--vcc-error, #f44336);
      }
      .cost-bar-tooltip .cost-tooltip-revenue {
        font-size: 16px;
        font-weight: 700;
        fill: var(--vcc-success, #4caf50);
      }
      .cost-loading {
        display: flex;
        align-items: center;
        gap: 8px;
        padding: 16px;
        color: var(--vcc-text2);
        font-size: 0.9em;
      }
      .cost-loading ha-icon {
        --mdc-icon-size: 18px;
      }
      @container (max-width: 388px) {
        .cost-range-btn {
          gap: 3px;
          padding: 7px 4px;
          font-size: 0.74em;
        }
        .cost-range-btn ha-icon {
          --mdc-icon-size: 14px;
        }
        .cost-mode-btn {
          padding: 6px 7px;
          font-size: 0.74em;
        }
        .cost-mode-btn ha-icon {
          --mdc-icon-size: 14px;
        }
        .cost-period-nav {
          grid-template-columns: 32px minmax(0, 1fr) 32px 32px;
          gap: 5px;
        }
        .cost-period-btn,
        .cost-refresh-btn {
          width: 32px;
          height: 31px;
        }
        .cost-period-label {
          font-size: 0.82em;
          white-space: normal;
          overflow-wrap: anywhere;
        }
        .cost-summary {
          grid-template-columns: repeat(3, minmax(0, 1fr));
          gap: 4px;
        }
        .cost-summary-item {
          padding: 7px 5px;
        }
        .cost-summary-item span {
          font-size: 0.68em;
        }
        .cost-summary-item strong {
          font-size: 0.78em;
          white-space: normal;
          overflow-wrap: anywhere;
        }
      }
      @container (max-width: 265px) {
        .cost-range-group { grid-template-columns: repeat(2, 1fr); }
        .cost-summary { grid-template-columns: 1fr; }
        .cost-summary-item { display: flex; align-items: center; justify-content: space-between; gap: 4px; }
      }
    `}}class ni extends le{static get properties(){return{hass:{type:Object},config:{type:Object}}}setConfig(e){this.config={...e}}_changed(e,t){this.config={...this.config,[e]:t},this.dispatchEvent(new CustomEvent("config-changed",{detail:{config:this.config}}))}render(){return this.config?z`
      <div class="editor">
        <div class="row">
          <label for="view">View</label>
          <select id="view"
            .value=${this.config.view||"settings"}
            @change=${e=>this._changed("view",e.target.value)}
          >
            <option value="overview" ?selected=${"overview"===this.config.view}>Overview</option>
            <option value="settings" ?selected=${"settings"===(this.config.view||"settings")}>Settings</option>
            <option value="plan" ?selected=${"plan"===this.config.view}>Plan</option>
            <option value="history" ?selected=${"history"===this.config.view}>History</option>
            <option value="diagnostics" ?selected=${"diagnostics"===this.config.view}>Diagnostics</option>
          </select>
          <small>Choose which view this card displays</small>
        </div>
      </div>`:j}static get styles(){return s`
      .editor { padding: 16px; }
      .row { display: flex; flex-direction: column; margin-bottom: 12px; }
      label { font-size: 0.85em; font-weight: 500; margin-bottom: 4px; color: var(--primary-text-color); }
      input, select {
        padding: 8px; border: 1px solid var(--divider-color, #e0e0e0);
        border-radius: 4px; font-size: 0.9em; font-family: inherit;
      }
      small { font-size: 0.75em; color: var(--secondary-text-color); margin-top: 4px; }
    `}}!async function(){if(void 0!==window.customPanelJS||void 0!==window.hassConnection){const e=Date.now()+6e4;for(;!window.customElements.get("home-assistant")&&Date.now()<e;)await new Promise(e=>setTimeout(e,50))}window.customElements.get(Ft)||window.customElements.define(Ft,si),window.customElements.get(Ot)||window.customElements.define(Ot,ni),window.customCards=window.customCards||[],window.customCards.some(e=>e.type===Ft)||window.customCards.push({type:Ft,name:"Victron Charge Controller",description:"Control and monitor your Victron ESS charge controller",preview:!0}),console.info("%c VICTRON-CHARGE-CONTROLLER-CARD %c v3.0.0 ","color: white; background: #03a9f4; font-weight: 700; border-radius: 4px 0 0 4px; padding: 2px 6px;","color: #03a9f4; background: transparent; font-weight: 700; border: 1px solid #03a9f4; border-radius: 0 4px 4px 0; padding: 2px 6px;")}();
