import { readonly, shallowRef, type Ref } from 'vue'

export interface ShellAuthority {
  developerCapabilityEnabled: Readonly<Ref<boolean>>
  setDeveloperCapability(enabled: boolean): void
}

export function createShellAuthority(): ShellAuthority {
  const developerCapabilityEnabled = shallowRef(false)
  return {
    developerCapabilityEnabled: readonly(developerCapabilityEnabled),
    setDeveloperCapability(enabled) {
      developerCapabilityEnabled.value = enabled === true
    },
  }
}
