const panel = document.querySelector('[data-team-push]');
const statusLine = panel.querySelector('[role="status"]');
const activateButton = panel.querySelector('[data-push-activate]');
const disableButton = panel.querySelector('[data-push-disable]');
const testButton = panel.querySelector('[data-push-test]');
const buttons = [activateButton, disableButton, testButton];
let registration, key, subscription;
let active = false;
let linked = false;

function showButtons() {
    activateButton.hidden = active || !linked;
    disableButton.hidden = !active;
    testButton.hidden = !active || !linked;
}

async function readResponse(response) {
    const data = await response.json().catch(() => ({}));
    if (!response.ok || response.redirected) {
        const error = new Error(data.message || 'Rechargez le planning et reconnectez-vous si nécessaire.');
        error.status = response.status;
        throw error;
    }
    return data;
}

function deviceRequest(action, data = subscription.toJSON()) {
    return fetch(panel.dataset.deviceUrl, {
        method: 'POST',
        headers: {
            'Content-Type': 'application/json',
            'X-CSRFToken': document.querySelector('meta[name="csrf-token"]').content,
        },
        body: JSON.stringify({...data, action}),
    }).then(readResponse);
}

async function runAction(action) {
    buttons.forEach(button => { button.disabled = true; });
    try {
        await action();
    } catch (error) {
        statusLine.textContent = Notification.permission === 'denied'
            ? 'Autorisez les notifications dans les réglages de cet appareil.'
            : error.message || 'Impossible de modifier les notifications.';
    } finally {
        buttons.forEach(button => { button.disabled = false; });
        showButtons();
    }
}

activateButton.addEventListener('click', () => runAction(async () => {
    subscription = subscription || await registration.pushManager.subscribe({
        userVisibleOnly: true,
        applicationServerKey: key,
    });
    const data = await deviceRequest('activate');
    active = true;
    statusLine.textContent = data.message;
}));

disableButton.addEventListener('click', () => runAction(async () => {
    const data = await deviceRequest('disable');
    active = false;
    await subscription.unsubscribe();
    subscription = null;
    statusLine.textContent = data.message;
}));

testButton.addEventListener('click', () => runAction(async () => {
    try {
        const data = await deviceRequest('test');
        statusLine.textContent = data.message;
    } catch (error) {
        if (error.status === 410) {
            active = false;
            await subscription.unsubscribe();
            subscription = null;
        }
        throw error;
    }
}));

async function initialize() {
    const isiPhoneOrIPad = /iPhone|iPad|iPod/.test(navigator.userAgent)
        || (navigator.platform === 'MacIntel' && navigator.maxTouchPoints > 1);
    const standalone = window.matchMedia('(display-mode: standalone)').matches || navigator.standalone;
    if (isiPhoneOrIPad && !standalone) {
        statusLine.textContent = 'Sur iPhone, ouvrez ce planning dans Safari. Touchez Partager, puis Sur l’écran d’accueil. Ouvrez ensuite l’icône Planning MSB.';
        return;
    }
    if (!('serviceWorker' in navigator && 'PushManager' in window && 'Notification' in window)) {
        statusLine.textContent = 'Les notifications nécessitent iOS 16.4 ou une version plus récente, ou un navigateur compatible Web Push.';
        return;
    }
    try {
        const response = await fetch(panel.dataset.configUrl);
        const configuration = await readResponse(response);
        linked = configuration.linked;
        const publicKey = configuration.publicKey.replace(/-/g, '+').replace(/_/g, '/');
        key = Uint8Array.from(atob(publicKey), character => character.charCodeAt(0));
        await navigator.serviceWorker.register(panel.dataset.workerUrl, {scope: '/team/planning/'});
        registration = await navigator.serviceWorker.ready;
        subscription = await registration.pushManager.getSubscription();
        if (subscription) active = (await deviceRequest('status')).active;
        if (!linked) {
            statusLine.textContent = 'Demandez à l’administrateur de vérifier que votre compte CRM et votre fiche équipe ont la même adresse e-mail et qu’elle est unique.';
        } else if (active) {
            statusLine.textContent = 'Notifications activées sur cet appareil.';
        } else if (Notification.permission === 'denied') {
            statusLine.textContent = 'Autorisez les notifications dans les réglages de cet appareil.';
        } else {
            statusLine.textContent = 'Recevez les alertes pour les prestations qui vous sont affectées.';
        }
        showButtons();
    } catch (error) {
        statusLine.textContent = error.message || 'Les notifications sont momentanément indisponibles.';
    }
}

initialize();
