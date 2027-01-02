# Built by `tools/kd package rpm` from the archive, which holds the files and the script that lays them out.
%global debug_package %{nil}
# Nothing is stripped, compiled or rewritten: the files are the ones the archive holds.
%global __os_install_post %{nil}

Name:           kite-droid
Version:        @VERSION@
Release:        1
Summary:        Android apps on a Linux desktop, each in a box of its own
License:        MIT AND LGPL-2.1-or-later AND BSD-2-Clause AND BSD-3-Clause
URL:            https://github.com/iwankurnia/kite-droid
Source0:        kite-droid-%{version}.tar.xz
ExclusiveArch:  x86_64
AutoReqProv:    no
Requires:       python3 >= 3.11, python3-gobject, gtk4, libglvnd-egl, libglvnd-gles, mesa-libgbm, libva
# GTK's names for Python need those of cairo, which are here and which nothing else asks for.
Requires:       gobject-introspection
Requires:       pipewire-libs, bubblewrap, passt, nftables, erofs-utils, e2fsprogs, ca-certificates
Recommends:     mesa-dri-drivers, mesa-libEGL, xdg-desktop-portal, xdg-desktop-portal-gtk, pipewire

%description
Runs Android 17 apps as ordinary, sandboxed processes: no emulator, no binder driver and no root.
Android itself is not in this package: `kite-droid setup` fetches Google's build after asking.

%prep
%setup -q

%install
sh ./install.sh --destdir %{buildroot} --prefix %{_prefix}

%post
python3 -m compileall -q %{_prefix}/lib/kite-droid/host %{_prefix}/lib/kite-droid/platform >/dev/null || :

%preun
if [ $1 -eq 0 ]; then
    find %{_prefix}/lib/kite-droid -name __pycache__ -type d -exec rm -rf {} +
    echo "kite-droid: your apps, their data and the fetched Android stay in each person's own folders:"
    echo "  ~/.local/share/kite-droid, ~/.config/kite-droid and ~/.local/state/kite-droid."
    echo "  Delete them to free the room (Android alone is about 1.2 GB; kite-droid remove-android)."
fi

%files
%{_prefix}/lib/kite-droid
%{_prefix}/bin/kite-droid
%{_prefix}/share/doc/kite-droid
%{_prefix}/lib/systemd/user/kite-droidd.service
%{_prefix}/lib/systemd/user/kite-droidd.socket
%{_prefix}/share/bash-completion/completions/kite-droid
%{_prefix}/share/zsh/site-functions/_kite-droid
%{_prefix}/share/fish/vendor_completions.d/kite-droid.fish
