# bash completion for kite-droid
_kite_droid() {
    local cur=${COMP_WORDS[COMP_CWORD]}
    if [ "$COMP_CWORD" -eq 1 ]; then
        local words="run stop logs install remove list info setup remove-android doctor settings"
        mapfile -t COMPREPLY < <(compgen -W "$words" -- "$cur")
        return
    fi
    case ${COMP_WORDS[1]} in
        run | stop | logs | remove | info | settings)
            local apps=${XDG_DATA_HOME:-$HOME/.local/share}/kite-droid/apps
            mapfile -t COMPREPLY < <(compgen -W "$(ls "$apps" 2>/dev/null)" -- "$cur")
            ;;
        *) compopt -o default ;;
    esac
}
complete -F _kite_droid kite-droid
