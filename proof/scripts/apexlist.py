"""Write the list of modules that apexd makes at boot, so that linkerconfig knows them."""
import os
a = '/w/work/apex'; o = ['<?xml version="1.0" encoding="utf-8"?>', '<apex-info-list>']
for n in sorted(os.listdir(a)):
    if os.path.isdir(f'{a}/{n}'):
        o.append(f'    <apex-info moduleName="{n}" modulePath="/system/apex/{n}.apex" preinstalledModulePath="/system/apex/{n}.apex" versionCode="370000000" versionName="" isFactory="true" isActive="true" lastUpdateMillis="0" provideSharedApexLibs="false"/>')
open(f'{a}/apex-info-list.xml', 'w').write('\n'.join(o + ['</apex-info-list>', '']))
