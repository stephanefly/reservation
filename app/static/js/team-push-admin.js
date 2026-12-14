document.querySelectorAll('[data-team-push-event]').forEach(form => {
    form.addEventListener('submit', async event => {
        event.preventDefault();
        const button = form.querySelector('button');
        const status = form.querySelector('[role="status"]');
        button.disabled = true;
        status.textContent = 'Envoi en cours…';
        try {
            const response = await fetch(form.action, {method: 'POST', body: new FormData(form)});
            const data = await response.json();
            status.textContent = data.message;
        } catch {
            status.textContent = 'Résultat indisponible. Vérifiez votre connexion au CRM.';
        } finally {
            button.disabled = false;
        }
    });
});
