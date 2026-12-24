package com.quantumquadtrees.console

import org.junit.Assert.assertEquals
import org.junit.Test

class PlacesTest {
    private val site = "https://console-home.fly.dev"

    private fun goes(place: Place, vararg addresses: String) =
        addresses.forEach { assertEquals(it, place, placeOf(it, site)) }

    @Test
    fun `the house's own pages open here`() = goes(
        Place.HOUSE,
        "$site/", site, "$site/home/console", "$site/config/integrations?domain=hue", "$site/console_music/",
        "HTTPS://Console-Home.fly.dev/console", "$site/history?q=a b|c",
    )

    @Test
    fun `a page that wants a sign-in gets the app's`() = goes(
        Place.SIGN_IN,
        "$site/sign-in", "$site/auth/authorize?response_type=code&client_id=x", "$site/_console/switch",
        "$site/_console/signout",
    )

    @Test
    fun `everything else is the browser's`() = goes(
        Place.BROWSER,
        "$site/_console/", "$site/_console", "$site/join?code=abc", "https://www.home-assistant.io/",
        "https://console-home.fly.dev.evil.example/", "https://console-home.fly.dev@evil.example/",
        "http://console-home.fly.dev/", "https://console-home.fly.dev:8443/", "mailto:a@b.example", "spotify:track:1",
    )

    @Test
    fun `a page can't reach into the phone`() = goes(
        Place.NOWHERE,
        "intent://x#Intent;package=com.example;end", "file:///sdcard/x", "content://x/y", "javascript:alert(1)",
        "data:text/html,x", "about:blank", "no scheme", "",
    )
}
