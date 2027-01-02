Name:           kite-droid-microg
Version:        @VERSION@
Release:        1
Summary:        microG for kite-droid
License:        Apache-2.0
URL:            https://github.com/iwankurnia/kite-droid
Source0:        kite-droid-microg-%{version}.tar.xz
BuildArch:      noarch
AutoReqProv:    no
Requires:       kite-droid
%global __os_install_post %{nil}

%description
The official release files of microG, unmodified, for apps that need Google's libraries.

%prep
%setup -q

%install
mkdir -p %{buildroot}%{_prefix}/lib/kite-droid
cp -R microg %{buildroot}%{_prefix}/lib/kite-droid/microg

%files
%{_prefix}/lib/kite-droid/microg
