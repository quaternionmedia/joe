// joe's Voice window alone, at /joe/voice/: for another program to show in a
// frame, or a browser window of its own.
import './style.css';
import { Capabilities } from './components/Capabilities.js';
import { Voice } from './components/Voice.js';

// No dock to open it in or close it from: it is there.
const ALWAYS = { isOpen: true, inFront: true, show() {}, close() {}, toggle() {} };

const voice = new Voice(document.getElementById('voice-panel'), ALWAYS);
voice.mount();
new Capabilities().load().then(capabilities => voice.limit(capabilities));
