document.addEventListener('DOMContentLoaded', () => {
    const inputNivel = document.getElementById('inputNivel');
    const inputXpAtual = document.getElementById('inputXpAtual');
    const inputMeta = document.getElementById('inputMeta');
    const calcOutput = document.getElementById('calcOutput');
    const calcGoalResult = document.getElementById('calcGoalResult');
    
    // Pega as traduções injetadas pelo Jinja2 no HTML
    const i18n = window.CALC_I18N || {};

    // Função para formatar números com separador de milhar
    function formatNumber(num) {
        // Usa o locale da página (pt-BR ou en-US)
        const lang = document.documentElement.lang || 'pt-BR';
        return num.toLocaleString(lang === 'en' ? 'en-US' : 'pt-BR'); 
    }

    // Fórmula: XP para sair do nível L = (L + 1) * 200 + 500
    function xpForLevel(level) {
        return (level + 1) * 200 + 500;
    }

    // Fórmula: XP total acumulado até o nível L = 100 * L * (L + 1) + 500 * L
    function totalXpForLevel(level) {
        return 100 * level * (level + 1) + 500 * level;
    }

    // Calcula o tempo estimado (considerando 1 mensagem por minuto)
    function formatTime(minutes) {
        if (minutes < 1) return i18n.less_than_min;
        if (minutes > 1440) {
            const days = Math.floor(minutes / 1440);
            const hours = Math.floor((minutes % 1440) / 60);
            return `${days}d ${hours}h`;
        } else if (minutes > 60) {
            const hours = Math.floor(minutes / 60);
            const mins = minutes % 60;
            return `${hours}h ${mins}min`;
        }
        return `${minutes}min`;
    }

    function updateMain() {
        const level = parseInt(inputNivel.value) || 0;
        const currentXp = parseInt(inputXpAtual.value) || 0;

        const totalXp = totalXpForLevel(level) + currentXp;
        const neededForNext = xpForLevel(level);
        const remainingXp = Math.max(0, neededForNext - currentXp);

        // Média de 20 XP por mensagem
        const messages = Math.ceil(remainingXp / 20);
        const timeStr = formatTime(messages);

        calcOutput.innerHTML = `
            <div class="calc-stats">
                <div class="calc-stat">
                    <div class="calc-stat-icon">📊</div>
                    <div class="calc-stat-body">
                        <span class="calc-stat-label">${i18n.xp_total}</span>
                        <span class="calc-stat-value">${formatNumber(totalXp)}</span>
                    </div>
                </div>
                <div class="calc-stat calc-stat--accent">
                    <div class="calc-stat-icon">🎯</div>
                    <div class="calc-stat-body">
                        <span class="calc-stat-label">${i18n.missing_next} ${level + 1}</span>
                        <span class="calc-stat-value">${formatNumber(remainingXp)} XP</span>
                    </div>
                </div>
                <div class="calc-stat">
                    <div class="calc-stat-icon">💬</div>
                    <div class="calc-stat-body">
                        <span class="calc-stat-label">${i18n.messages}</span>
                        <span class="calc-stat-value">~${formatNumber(messages)}</span>
                    </div>
                </div>
                <div class="calc-stat">
                    <div class="calc-stat-icon">⏱️</div>
                    <div class="calc-stat-body">
                        <span class="calc-stat-label">${i18n.time}</span>
                        <span class="calc-stat-value">${timeStr}</span>
                    </div>
                </div>
            </div>
        `;
    }

    function updateGoal() {
        const targetLevel = parseInt(inputMeta.value) || 0;
        const currentLevel = parseInt(inputNivel.value) || 0;
        const currentXp = parseInt(inputXpAtual.value) || 0;

        if (targetLevel <= currentLevel) {
            calcGoalResult.innerHTML = `<p class="calc-goal-msg">${i18n.goal_reached} ${targetLevel}!</p>`;
            return;
        }

        const targetTotalXp = totalXpForLevel(targetLevel);
        const currentTotalXp = totalXpForLevel(currentLevel) + currentXp;
        const stillMissing = Math.max(0, targetTotalXp - currentTotalXp);

        const messages = Math.ceil(stillMissing / 20);
        const timeStr = formatTime(messages);

        calcGoalResult.innerHTML = `
            <div class="calc-stats calc-stats--mini">
                <div class="calc-stat">
                    <div class="calc-stat-body">
                        <span class="calc-stat-label">${i18n.xp_at_level} ${targetLevel}</span>
                        <span class="calc-stat-value">${formatNumber(targetTotalXp)}</span>
                    </div>
                </div>
                <div class="calc-stat calc-stat--accent">
                    <div class="calc-stat-body">
                        <span class="calc-stat-label">${i18n.still_missing}</span>
                        <span class="calc-stat-value">${formatNumber(stillMissing)} XP</span>
                    </div>
                </div>
                <div class="calc-stat">
                    <div class="calc-stat-body">
                        <span class="calc-stat-label">${i18n.messages_short}</span>
                        <span class="calc-stat-value">~${formatNumber(messages)}</span>
                    </div>
                </div>
                <div class="calc-stat">
                    <div class="calc-stat-body">
                        <span class="calc-stat-label">${i18n.time}</span>
                        <span class="calc-stat-value">${timeStr}</span>
                    </div>
                </div>
            </div>
        `;
    }

    // Adiciona eventos para atualizar em tempo real
    if (inputNivel && inputXpAtual) {
        [inputNivel, inputXpAtual].forEach(el => el.addEventListener('input', updateMain));
    }
    if (inputNivel && inputXpAtual && inputMeta) {
        [inputNivel, inputXpAtual, inputMeta].forEach(el => el.addEventListener('input', updateGoal));
    }

    // Inicializa os cálculos na primeira carga
    updateMain();
    updateGoal();
});