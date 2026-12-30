package com.android.internal.view.menu; public interface MenuPresenter { interface Callback { void onCloseMenu(MenuBuilder m, boolean a); boolean onOpenSubMenu(MenuBuilder m); } }
