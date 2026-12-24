package com.quantumquadtrees.console

import java.net.URI
import java.net.URISyntaxException

/** Where a link goes when the window is asked to open it. */
enum class Place {
    /** A page of the house: here. */
    HOUSE,

    /** The site wants a sign-in: the app's own (SignIn.kt), since Google refuses to sign in inside an app's window. */
    SIGN_IN,

    /** Anything else, and Console's own site, where the browser is the one signed in. */
    BROWSER,

    /** Not a link a page gets to open. */
    NOWHERE,
}

fun placeOf(address: String, site: String): Place {
    val to = try {
        URI(address)
    } catch (e: URISyntaxException) {
        // Pages may write addresses Java finds untidy (a space, a |). Where it goes is settled before those.
        try { URI(address.substringBefore('?').substringBefore('#')) } catch (e: URISyntaxException) { return Place.NOWHERE }
    }
    val scheme = to.scheme?.lowercase() ?: return Place.NOWHERE
    if (scheme in setOf("intent", "file", "content", "javascript", "data", "blob", "about")) return Place.NOWHERE
    val home = URI(site)
    if (scheme != home.scheme || !home.authority.equals(to.rawAuthority, ignoreCase = true)) return Place.BROWSER
    val path = to.path.orEmpty()
    return when {
        path == "/sign-in" || path == "/_console/switch" || path == "/_console/signout" -> Place.SIGN_IN
        path == "/auth/authorize" -> Place.SIGN_IN // Home Assistant's pages lost their sign-in, or signed out
        path == "/_console" || path.startsWith("/_console/") || path == "/join" -> Place.BROWSER
        else -> Place.HOUSE
    }
}
